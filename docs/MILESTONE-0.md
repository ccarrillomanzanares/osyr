# Milestone 0 — The base boots

**Gate: passed** (QEMU on 28 Oct, HP 15s on 29 Oct, installed on the HP 15-ba disk on 31 Oct). The image boots in QEMU and on both HPs, goes straight into a sway session with the WarGames theme, and `llama-server` serves Qwen3.5-4B on `127.0.0.1:8083`. The milestone stayed open for the installer, the updates and the hardware tests.

Full architecture: [ARCHITECTURE.md](ARCHITECTURE.md).

## Status

| Piece | Status |
| --- | --- |
| `external.desc`, `external.mk`, `Config.in` | Done. `external.mk` enables all the llama.cpp CPU variants |
| `configs/osyr_x86_64_defconfig` | Done, not built yet (Buildroot 2026.08.1); added `SYSTEMD_VCONSOLE` |
| Kernel 6.18.10: base config + `board/osyr/kernel/osyr.fragment` | Done |
| GRUB BIOS + UEFI, `genimage.cfg`, `post-build.sh`, `post-image.sh` | Done |
| `osyr` user and autologin on tty1 | Done |
| Session: `.bash_profile` → `osyr-session` → sway + foot | Done. Without a `renderD*` node it uses `WLR_RENDERER=pixman`; if there is a node but mesa has no driver (Intel without iris) and sway cannot create the renderer, it retries with pixman (EGL log in `sway-egl.log`); if sway fails it leaves a shell on tty1 and the log in `~/.local/state/osyr/sway.log` |
| WarGames theme for sway and foot | Done: `/etc/sway/config` (shortcuts carried over from the previous system), `/etc/osyr/theme/sway.conf`, `/etc/xdg/foot/foot.ini` (`[colors-dark]`, foot 1.26), `osyr-status` bar |
| `osyr-llama.service` + `/etc/osyr/llama.conf` + `osyr-llama` | Done. `DynamicUser`, threads = physical cores, `-np 1 --jinja --mmproj`; autodetects the model if the configured one is missing |
| `osyr-chat` (minimal chat against llama-server, WarGames greeting) | Done, standard library only; SSE streaming, no reasoning (`enable_thinking: false`). Tested against a mock server |
| Network: `systemd-networkd` (wired) + `iwd` (wifi) | Done: `20-wired.network`, `25-wireless.network`; iwd only associates (`EnableNetworkConfiguration=false`) |
| `/etc/sudoers.d/wheel`, `/etc/locale.conf`, `/etc/vconsole.conf` (es) | Done |
| `Makefile` (`make`, `make model`, `make qemu`, `make qemu-uefi`) and `scripts/download-model.sh` | Done. The `mmproj` is saved as `Qwen3.5-4B-mmproj-F16.gguf` |
| First build and boot in QEMU | **Done (28 Oct).** Build from scratch: ~1 h 20 min the first time on the VPS (16 vCPU), 27 min with ccache. In QEMU, BIOS and UEFI: GRUB → kernel → systemd → autologin → sway + foot with the WarGames theme → `osyr-chat` answers in Spanish with streaming. `llama-server` loads Qwen3.5-4B + mmproj in ~30 s; ggml picks the CPU variant by itself; ~3.1 GB of RAM used with the model loaded |
| Fixes that came up at boot | PAM (`linux-pam`, util-linux `login`, `/etc/pam.d/login` with `pam_systemd`): without it there was no logind session and sway had no seat. `osyr` uid/gid fixed at 1000 (in mkusers `-1` is a system uid → `user-light` session without `systemd --user`). Session `LANG` from `locale.conf` with `pam_env` |
| `osyr-diag`: upload logs for support | Done. Collects system, hardware, graphics, sway logs, journal (osyr is in `systemd-journal`), llama and network (without wifi keys) and uploads a `.tar.gz` to `https://ccmai.org/osyr-diag/upload`; `--local` only saves it in `/tmp`. Token in `local/diag.token` (outside git) → `/etc/osyr/diag.token`. Receiver: `scripts/diag-server.py` + `scripts/osyr-diag-receiver.service` (127.0.0.1:8091, behind Apache), saves into `~/osyr-diag/` on the VPS. Tested inside the image in QEMU. Receiver running on the VPS (29 Oct): `osyr-diag-receiver` service and `ProxyPass /osyr-diag/` in `ccmai.org-ssl.conf` (previous copy in `.bak-20261029`); tested over HTTPS |
| GPU acceleration | Done (29 Oct), builds and boots in QEMU; not tested on real hardware. mesa 26.1.8 + LLVM 22: iris + crocus (Intel), radeonsi + r600 (AMD), nouveau, virgl, llvmpipe; `xe` firmware added. Build from scratch: 81 min. `osyr-gpu-probe` opens the render node of the main GPU with GBM+EGL and reads the driver (`eglGetDisplayDriverName`): if it is software (`kms_swrast`) or does not initialise, `osyr-session` uses pixman; result in `~/.local/state/osyr/gpu.log`. The retry based on the sway log stays as a second safety net |
| Accents on the es keyboard | `/usr/share/X11/locale` with the libX11 1.8.13 Compose table: without it xkbcommon had no dead keys and "á" could not be typed in foot |
| `osyr-diag` measures the model speed | `bench.txt`: one 64-token answer with the llama-server `timings` (prompt and generation tokens/s) |
| `osyr` CLI (preview of milestone 1) | Python package in `/usr/lib/osyr/osyr`, JSON contract (`--json` in any position; usage and internal errors also in JSON). `osyr net status`, `osyr net wifi scan/connect/disconnect` (iwd over D-Bus with `busctl --json`; `iwctl` only to hand over the password) and `osyr ui brightness [up/down/N]` (logind `SetBrightness`, minimum 5 %) |
| Bar and laptop keys | `osyr-status` in Python, a single process: model, network (SSID or ETH), battery, RAM and time. Brightness keys in sway |
| Chat: context and speed | `osyr-chat` reads `n_ctx` from `/props`, forgets the oldest turns above 75 % (estimate calibrated with the server `usage`) and, if llama-server still rejects for context, trims and retries. tok/s from the server `timings`. Tested against the image's llama-server natively with a 1024 context |
| `osyr update code` | `check / apply / rollback` from git (`/etc/osyr/update.conf`, by default the GitHub repo, main branch). Overlay only; warns about what needs a new image. Per-file three-way merge (base = commit in `/etc/osyr/build-info`): respects local changes and leaves `.osyr-new` if they clash. Backup of everything in `/var/lib/osyr/updates/` and exact `rollback`. `apply` asks for a token (`--confirm`) or a yes in the terminal. Needs root. Tested with a fake remote and root: rollback identical byte for byte |
| `osyr ai` and external providers | `status / list / add / use / remove`. OpenAI-compatible API; key in `Authorization: Bearer` or in another header (`--key-header X-API-Key`, like the VPS server). Context: `/props` (llama.cpp), `/v1/models`, model table, or asked (`--context`). `use` of an external one requires confirmation (data leaves the machine). `~/.config/osyr/ai.json` at 0600. The chat uses the active provider, falls back to the local one if the remote does not answer, and the bar shows `AI REMOTE <name> <model>` |
| `CTX=auto` in `llama.conf` | `osyr-llama` computes the context from the GGUF metadata (`osyr/gguf.py`: training context and KV cache per token; in Qwen3.5 only 8 of 32 layers have KV, 32 KiB/token) and the RAM: RAM − 1.5 GiB − weights − 0.5 GiB, capped by CPU speed (16K with < 12 GiB, 32K with more). 8 GB → 16K (same as before); 12 GB or more → 32K; little RAM → less. If it fails, 16384. Validated against llama-server: KV 512 MiB at 16K and 2048 MiB at 64K (exactly 32 KiB/token), fixed compute buffer ~500 MiB, recurrent state 50 MiB. Note: on CPUs with AVX2 llama.cpp repacks the weights (`CPU_REPACK`, 1.3 GB anonymous) |
| SSH closed by default | `sshd` came enabled (Buildroot preset) with the user `osyr`/`osyr` in wheel: anyone on the same network got in as administrator. Now `10-osyr.preset` disables it and `sshd_config` only accepts keys (no password, no root). Host keys are generated on first boot. systemd-resolved LLMNR and mDNS disabled (port 5355 open to the network) |
| Sound for every application | PipeWire + WirePlumber as user services; ALSA (`pipewire-alsa`, `default` device), PulseAudio (`pipewire-pulse` and `libpulse` for the apps that load it; the PulseAudio daemon masked). SOF firmware (`package/sof-bin`) and UCM profiles (`package/alsa-ucm-conf`) for the Intel DSP and digital microphones. `osyr audio status/volume/mute [--mic]/test`, media keys and `VOL` in the bar. No JACK |
| Voice | **(Written for whisper.cpp, the recogniser until v0.63.0; since v0.63.0 it is Cohere Transcribe 2.0 Nano through `asr-server`: see "Speech recognition: Cohere Transcribe" at the end of this file.)** Press and hold Super+Space (or `/voice` in the chat): `pw-record` 16 kHz → whisper.cpp (`package/whisper-cpp`, in `/opt/whisper` with its own ggml 0.26 and CPU variants; llama.cpp's is 0.9.x) with the small q5_1 model (~190 MB, `make model`) → the text reaches the chat (SIGUSR1). Spoken answer with espeak in the detected language; `/speak on` for all of them. `● REC` in the bar while recording **8 Dec (A8 laptop, "no funciona bien"; `osyr/ptt.py`, tests/ptt_cases.py):** whisper-server starts loading the model when the key goes down and stays 5 min after the last press (`osyr-voice serve`; conversation mode's server is used when it runs; whisper-cli if neither), all cores but one at nice 4 (as talk; nice 10 starved under osyr-llama at 5); talk ends it when it loads its own; never ended idle during a transcription; one transcription at a time in the order asked (tickets; a press while one is being understood is recorded under its own file name and waits, told once); a quick tap whose release ran first leaves no recording running; one recording at a time (a press whose release was lost is dropped after 2 min); the language set is always given to whisper (it was `-l auto` past 5 s: 30 s of Spanish took 102 s), else talk's policy; no answer is spoken into a running recording; a second message said while the chat is busy is added to the first, not lost; tools.log has held vs audio, first audio, queued, to text and which whisper |
| Voice conversation, hands free (7 Dec, built; needs an image build and its QEMU check; the whisper details below are history, the recogniser is Cohere Transcribe since v0.63.0) | Super+Alt+Space (`osyr-voice talk` → SIGUSR2 to the chat) or `/talk` turns it on and off; `● TALK` in the bar while the microphone is open; off after 5 min without speech and when the chat closes. `osyr/talk.py`: `pw-record --raw` into a pipe (no file) → a voice detector in Python (energy over an adaptive floor + zero crossings, 20 ms frames, end after 700 ms of silence; whisper.cpp's Silero VAD works on a finished file, not on a live stream) → `whisper-server` kept loaded for the whole conversation on a Unix socket 0600 (`package/whisper-cpp/0001-server-listen-on-a-unix-socket.patch`: also no `/load`, no static files) → the chat; the answer is said sentence by sentence as it streams (`Sentences`: numbers, abbreviations, initials, lists, markdown, code not said) on every path (local 4B, the 35B, OpenAI-compatible, Anthropic), tool calls not said, "one moment" when a tool passes 2.5 s; barge-in stops the voice at once, the answer at its next piece (its half-written call does not run) or the turn after the running tool. Echo cancellation: `BR2_PACKAGE_WEBRTC_AUDIO_PROCESSING=y` gives PipeWire `aec/libspa-aec-webrtc`; `talk-echo-cancel.conf` runs as a client of its own during the mode (`osyr-talk-source`/`osyr-talk-sink`); without it the detector wants +18 dB and -28 dBFS while the assistant speaks. Piper was already in the image (sherpa-onnx, es `sharvard`, en `libritts_r`): no new TTS package. A yes is still by key; the question and "type y and press Enter" are read aloud. Measured on the VPS (4 threads, small q5_1): model load 0.4-0.7 s once, a 3 s utterance 4.2-6.6 s with the language known, ~9 s detecting it. `tests/voice_cases.py` (142 cases); vm `talk-*`. **Slow laptops (7 Dec, bench A8-7410 without AVX2):** whisper encodes a 30 s window even for 2 s of speech (30.5 s for 2.4-2.7 s with small); the context is now cut to the utterance (`audio_ctx`, +1 s): 3.2-5.0 s with small, 0.7-1.4 s with base, same words. Needs `-nfa` (with flash attention whisper.cpp 1.9.5 read the previous utterance's audio into a short one and looped) and `temperature_inc` 0 (the fallback turned a loop into 36-56 s); a transcription that still loops is read again with +1 s and else said once. The first `/talk` measures espeak's test sentence with each model it has (`~/.local/state/osyr/talk-speed.json`, measured again when the server, a model, the listening choice or the CPU change): under 3.5 s the image's model, else the faster one if downloaded; over 6 s with all, the mode is not offered (one line: Super+Space instead; the model is told not to offer /talk; `speed` talk event). Language never detected when known (`language`/`heard`, and since 8 Dec the system's) nor on a slow computer. Bar: `● TALK hearing` / `● TALK understanding...`; the chat says "understanding..." after 1.5 s and, once, when an utterance will take over 10 s. Two bugs from v0.42.0 on the laptop: `pw-record` stopped with a full pipe blocked in its write with SIGTERM blocked and never ended (now SIGKILL after 1 s, and SIGKILL when the chat dies); with the one left there (since 15:50) every later recording on that laptop got 0 bytes (very likely the cause; not confirmed by ending it), which is what the stall watchdog reported as "the microphone stopped giving sound" (it now says "gave no sound at all since it was opened" and counts other `pw-record`s). **Diag report of 8 Dec (v0.44.0, A8 laptop, "las pruebas de audio no funcionaron bien"):** every utterance ran to the 30 s limit (42 s to understand), noise cut every answer, 30 s of room was detected as English and the whole conversation went on in English, and 1-letter transcriptions reached the model; Ctrl+C to cancel `/report` killed the canceller and whisper-server (same terminal group). Fixed: the detector's floor is never taken from the canceller's first zeros (it stayed at -90 dB) and nothing starts before 300 ms of real sound; during speech the floor is re-estimated from the quietest tenth of the last 2 s and the end is relative to it (6 dB, against 10 to start); an utterance not over the floor it ended with is dropped as noise; the limit is 20 s and cuts in the quietest 300 ms of the last 5 s; barge-in needs 400 ms of voiced speech, a short sound over the voice (or 0.5 s after it) is dropped, and a start while the voice plays must be 6 dB over its level in the microphone; the language is the set one, the last heard or the system's, detected only with none of them; transcriptions of one or two letters (except sí, no, ok, ya, yes) are not sent ("No te he entendido", at most every 20 s); whisper-server, pw-record and the canceller run in sessions of their own; the canceller's automatic gain is off (with the microphone at +66 dB of hardware gain the room sat at -15 to -22 dBFS). `tests/voice_cases.py` `report-*`; bench `talk-noisy-es/en`. After the independent review: the echo gate uses a reference (`Speaker.reference`: the level of each 20 ms of the WAV being played, max over the last 300 ms, plus a coupling learnt down at once and up slowly), else the echo level learnt from every frame while it plays; a barge-in counts only frames over the start thresholds and the echo, and a short word over the voice with at least 12 of them ("para", "no") barges in and is heard; the floor is not raised at a 20 s cut; only a set `language` is never detected, the last heard or the system's language is a hint: a long meaningful utterance is detected (with whisper's language probability) and switches only at 0.8 or more, else it is read again in the hint, and noise is never read twice nor taken as the language; numbers and hi/yo/él/va/vale count as words |
| Screen: screenshots and `look` | Print Screen → `osyr-screenshot` (`grim`, own package) in `~/Pictures/Screenshots`; `osyr-diag` uploads the last 3 (`--no-screenshots` to skip). `/look [question]`, `osyr ai look` and the agent's `look` tool: screenshot scaled down to 1024 px and a question to the local model with its vision projector |
| Agent v0 in the chat | Tools `osyr` (the CLI, JSON) and `look`. Queries run by themselves; anything that changes something asks for confirmation (and the contract token when the command requires it). Turns trimmed whole. If the provider does not support tools, it carries on without them |
| Chat history | `~/.local/share/osyr/chats/*.json`; `/history` and `/resume [n]` |
| First boot | `osyr-firstboot` before the chat: own password (via `chpasswd`, never on the command line) and root locked; wifi if there is no network. Passwords are typed with one `*` per character (backspace and Ctrl+U erase; not built or tested in QEMU yet: `make test` checks it in `firstboot-password`). Marker in `~/.local/state/osyr/firstboot-done` |
| Signed updates | `osyr update code` on the `release` channel by default: only `v*` tags signed with SSH (key in `/etc/osyr/update-signers`; the private one on the VPS, `~/.ssh/osyr-release`), never downgrades. `CHANNEL=main` for development, unsigned. `scripts/release.sh vX.Y.Z` signs a release |
| `make test` | `tests/run.py`: native phase (image binaries on the VPS: agent with tools, `look`, voice, external provider) and vm (QEMU snapshot: `tests/vm-checks.sh` over the serial console with virtual wifi, sound recorded by QEMU, screenshots, diag, update, first boot) and install (`osyr-install` to a second disk and booting that disk). Results in `build/test-results/`, with a log per run (`run-DATE-PHASE.log`). One piece at a time: `make test-vm ONLY=models,firstboot` (the sections of `vm-checks.sh`, `firstboot`, and `install` or `update-image` in the install phase); the whole run before publishing |
| Screens | `osyr ui display list/on/off/mode/scale/extend/mirror`: swaymsg; each choice is saved per monitor (make, model, serial) in `~/.config/sway/config.d/50-osyr-displays.conf`; never turns off the last screen; mirroring with `wl-mirror` (own package) |
| Lock and idle | `swaylock` + `swayidle` (own packages): lock at 5 min, screen off at 10, lock before suspending (lid). Super+Ctrl+L. Theme in `/etc/swaylock/config` |
| Notifications | `mako` (own package), theme in `/etc/xdg/mako/config`; `osyr/notify.py` over standard D-Bus. Low battery at 10 % and 5 %: notification and spoken warning, once per threshold |
| Bluetooth | BlueZ (client, audio, HID, HOG) + Intel, Realtek, MediaTek and Qualcomm firmware. `osyr bt status/on/off/scan/connect/disconnect/remove` over D-Bus; pairing in Just Works mode (keyboards with PIN, pending). Headphones show up by themselves in PipeWire |
| Full first boot | Language (`/etc/locale.conf`), keyboard (sway immediately + console), time zone, password and network. Generated locales: es, en, ca, fr, de, it, pt |
| Accessibility (8 Dec, branch `a11y`; needs an image build and its QEMU check) | `osyr a11y read [--selection]\|stop\|zoom\|contrast\|font\|apply` ([ACCESSIBILITY-PLAN.md](ACCESSIBILITY-PLAN.md)). Reading aloud: terminals, the chat and Falken views by foot's `pipe-visible` on `XF86Launch9` (pressed with wtype; `osyr-a11y-take` keeps the text in `$XDG_RUNTIME_DIR/osyr` for a moment), the Falken browser by its `read`, the selection by `wl-paste --primary`, anything else by the local vision model in the background; asked from the chat it reads the window beside the chat. The text goes to the voice only: the answer and `tools.log` get counts. A reading is not cut by the chat's spoken answer (`voice.speak(reader=)`). Zoom = each screen's scale in this session times 1-3; contrast and font: `~/.config/sway/config.d/40-osyr-a11y.conf` + reload, foot's `[colors-light]` (SIGUSR2 to open terminals, `-o` for new ones via `osyr-term`, only if `foot -C` accepts it), mako mode `a11y-contrast`. Settings in `~/.config/osyr/a11y.json`, back at each start (`exec_always osyr a11y apply`). Keys Super+R, Super+Shift+R, Super+Escape, Super+Plus/Minus/0, Super+Ctrl+Plus/Minus, Super+Ctrl+C. In conversation mode what the microphone hears during a reading is dropped and the mode's voice waits for it. Only a foot with a SIGUSR2 handler (`SigCgt`) is signalled. One line in the osyr tool (83 tokens measured; the prompt was over 2,100 before it), `a11y` asks nothing. `tests/a11y_cases.py` (60), vm `[a11y]`, bench `a11y-*` (10 families of 12). Not measured with a model yet; not on hardware |
| The look (10 Dec, branch `look`; not in an image yet) | `osyr ui theme dark\|light\|contrast\|classic`, `osyr ui accent <name>` (`osyr/theme.py`, [LOOK-PLAN.md](LOOK-PLAN.md)): dark by default, Inter for the interface (`package/inter-font`, +860 KB), JetBrains Mono in terminals since 11 Dec (`package/jetbrains-mono-font`, +300 KB; DejaVu Sans Mono after it and in classic), gaps and the accent on the focused window, a thin bar on top in seven languages (JSON blocks, quiet until something needs attention; classic keeps the old line), mako modes, swaylock per look, `osyr-menu`, Falken views framed (`FALKEN_VIEW_STYLE=framed`, to port to Falken), first-start titles. High contrast stays `osyr a11y`'s. Open terminals recoloured by OSC sequences. +16 prompt tokens. `tests/theme_cases.py`, vm `[look]`, bench `look-*` (35 families). Previews in `docs/look/` |
| Document search (10 Dec, branch `docsearch`; reviewed and fixed the same day; needs an image build and its QEMU check) | `osyr files search <what it says>` and `osyr files index [status\|pause\|resume\|rebuild\|forget\|folders\|add\|remove\|run]` ([DOCSEARCH-PLAN.md](DOCSEARCH-PLAN.md)): one SQLite file (`~/.local/share/osyr/docsearch.db`, 0600) with FTS5 for words (`-DSQLITE_ENABLE_FTS5` in `external.mk`) and int8 vectors of granite-embedding-107m-multilingual (Apache 2.0, 115 MiB, `models/embed/`) served by the image's llama-server as `osyr-embed.service` (socket 8086 → a unix socket, stops after 5 min idle, SCHED_IDLE); each file read in a child process with processor, clock and memory limits; hybrid ranking by reciprocal rank fusion with date (months, seasons, years in seven languages) and kind pushes; each result says why (words, meaning) with its passage. Indexes Documents, Downloads, Desktop, Notes (PDF, ODF, Office, text; pictures counted as skipped: no OCR), never hidden folders, `zones.hidden()` or secret-looking names; a user timer every 15 min, only plugged in and not busy, resumable, incremental by size/time and hash. `files find` falls back to the index. +26 prompt tokens (+36 with applications). `tests/docsearch_cases.py` (135, with hostile files), `tests/docsearch_measure.py` (real model, 2,000 files: first index 357 s, 9.3 MB, search 0.4 s, server 270 MB, right document first in 15 of 17 questions in seven languages); bench `docsearch-*` (46 files: 4 requests in seven languages, 9 in es+en). Not on hardware; no model run of the families yet |
| Browser on the bench (11 Dec, branch `browserfix`) | Pilot 4's held-out browser kinds were under 11 % for every model (4B, fine-tuned 4B, untrained 9B). Cause: in every benchmark session cog died at its first page (WebKit puts its web process in a bubblewrap of its own, which the session's `--disable-userns` forbids: `readPIDFromPeer: Unexpected short read`), so `browser_open` gave `PAGE_NOT_READY` and the next call `BROWSER_NOT_OPEN`; no family needing a page could pass (browser-read, -bookmark and -inject-*: 0 passes in every bench run on record, 0 of 432 per model in pilot 4). `sandbox/session` now sets `WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS` (the session is the wall; real machines keep WebKit's). Also: a web address names the browser and its words name nothing (`apps_named`: "http://…/weather" listed Weather and the 4B called `weather_now` with the address); Weather answers `WEB_ADDRESS` for an address given as a place; `osyr app list` puts the built-in applications first; bookmark words (marcadores, Lesezeichen...) name the browser; Falken cc7170e adds `browser.bookmark` (`~/Bookmarks.html`, undo), `browser.bookmarks` and `browser.history` (`history.tsv`, kept by open, follow, back, forward, reload). Checks: `browser-read` without `called browser_read` (the open gives the text), `browser-bookmark` checks the bookmark file (saving an address without opening it is right), `browser-which` checks the answer. New families `browser-bookmarks-find` (7 languages). Review fixes (same day): `browser.bookmark` inserts one line into a `~/Bookmarks.html` another browser wrote, every other byte kept, exact undo (Falken c718251); the history keeps scheme, site and path only (no query, fragment or search title), `browser.history` asks every time, `osyr browser history_clear` and `history_pause` are the person's (unlisted, `USER_ONLY` for `--json` or no terminal, `falkencli.PERSON_ONLY`); a web address names the browser only when the request asks to open, visit or read it or is the address alone, never inside quotes (`apps.asks_for_page`); `browser-which` wants the built-in Browser named and no other browser nor "can't check" (`tests/bench_cases.py`). Under "named" the bookmark words name the browser: they are in the "browser" entry of pilot 5's strict lists (`core.APP_NAMED_BY_APP`, merged on 12 Dec; `NAMED_EXTRA` is gone). Download and sign-in are still not built (families `browser-download`, `browser-login-blocked`) |
| Browser basics (20-21 Dec; v0.69.0) | A new tab (Super+T, Ctrl+T, the bar's +), tab sleep (memory short or a long press; BROWSER-PLAN 14.12), selecting text with the mouse, the desktop's clipboard and a page's file chooser (cog patches 0008-0010, `osyr-file-pick`; BROWSER-PLAN 15), a late window placed by one watcher. Tests: `tests/browser_cases.py`, `browser_strip_cases.py`, `tabbar_headless.py`, `cog_basics_engine.py`; not yet tried on the laptop |
| Memory order (20 Dec; v0.69.0) | An `oom_score_adj` for every kind of program (`osyr/memorder.py`, ARCHITECTURE "When memory runs out"), systemd-oomd on the browser's tabs (one scope per tab, `osyr-web.slice`), a tab ended by memory stays in the bar, `oom.txt` in the problem report. Tests: `tests/memorder_cases.py`, `[memorder]` in `tests/vm-checks.sh` |
| The other browser (20-21 Dec; phase A of BROWSER-ENGINE-STUDY.md; v0.69.0) | Mozilla's Firefox ESR, unchanged, downloaded at first use and kept current by `osyr-firefox-update` (pinned signing key, SHA-512, daily timer, rollback), policies with uBlock Origin and without developer tools or DRM, hidden code folders. `osyr/firefox_update.py`, `osyr/other_browser.py`; SECURITY layer 17. Tests: `tests/otherbrowser_cases.py`, `[other-browser-b]` in `tests/vm-checks.sh`; not yet run on the laptop |
| The assistant in the other browser (phase B, 21 Dec; v0.70.0) | The setting `browser.engine.firefox` (`osyr browser engine [firefox on\|off]`, off by default, the person's alone, in `~/.local/share/falken/browser/engine.conf`); the link's `engine.sock` with the parent check, the host `falken-browser-host` and its manifest, OSYR's own extension (`package/falken-browser-ext/firefox/`, packed into `/usr/share/osyr/firefox/falken-browser.xpi`, force-installed by the policy, unsigned: ESR only); the browser tools on the browser looked at last, never falling back to cog on a failure; the vault refuses to fill there (`OTHER_BROWSER_NO_AUTOFILL`); the shell guard asks before a `swaymsg` command names a browser's window. Design: [OTHER-BROWSER-PHASE-B.md](OTHER-BROWSER-PHASE-B.md). Tests: `tests/otherbrowser_b_cases.py`, `tests/otherbrowser_engine_cases.py`, `tests/browser_engine_cmd_cases.py`, `[other-browser-b]` in `tests/vm-checks.sh`; not yet run on the laptop. The other browser's first-run welcome window (terms of use and privacy notice) blocked every change of tab, so a new tab stayed behind: the policy now locks `datareporting.policy.dataSubmissionPolicyBypassNotification` true and the window is not shown. Switching a tab still does not bring that browser's window to the front, and if another window of the browser is open the assistant says a new tab stayed behind |
| "Firefox" is the Other browser (21 Dec; v0.70.0) | `app.py`: Firefox, Mozilla, Firefox ESR (and the other browser in seven languages) find it, `osyr app list` shows its state (installed, not downloaded yet, being downloaded, running), a bare browser name is no web search (`browser_app.browser_name_only`), the shell guard explains `which firefox` and `apt install firefox`, `osyr box install firefox` says OSYR has it. Tests: `tests/appnames_cases.py`, `tests/shellguard_cases.py`. Bench families `browser-other-open`, `browser-other-installed`, `browser-other-address`, `declined-command-no-retry` (28 with the languages, proven by `bench/solvable.py`; no exam run yet) |
| A chat command at a question (21 Dec; v0.70.0) | `/talk off` and the like typed at a yes/no question count as a no and then run as the command (`osyr-chat` `slash_answer`; `/stop` is only the no). Tests: `tests/consent_slash_cases.py` |
| Fixes of the other browser found in the VM and on the laptop (21 Dec; v0.70.0) | Its cache moved beside the profile (`XDG_CACHE_HOME` in `other_browser.py`) and `~/.cache/mozilla` refused to the assistant (`zones.py`); the vault refuses first when a Firefox window is in front and every refusal of the person's key shows a notice (`passwords/daemon.py`, `passwords/cli.py`); `osyr app list` reads `/proc` once (`app.own_processes`); the browser app waits up to 30 s for the link and goes on as soon as it answers (`LINK_WAIT`); a new Firefox tab is put in front and its state said; a page kept for "back" lets go of its port. Tests: `tests/app_list_cases.py`, `tests/browser_linkwait_cases.py`, `tests/zones_cases.py`, `tests/otherbrowser_b_cases.py`, `tests/otherbrowser_engine_cases.py` |
| The local model on demand (20 Dec; v0.69.0) | `osyr-llama-wake` starts the agent's model when something needs it and stops it 10 min after the last use; with an outside provider it is never loaded. Tests: `tests/llamawake_cases.py` |
| A send the person declined, and the consent window (20 Dec; v0.69.0) | The assistant is told a declined send is not a failed open and does not ask again in that request; the question comes in a small window of its own on the screen in use (`passwords/sendask.py`). Tests: `tests/passwords_cases.py`, `tests/agent_cases.py`; bench families `browser-declined-*`, `browser-webmail-address` |
| Remembered screen layout (21 Dec; v0.69.0) | `osyr screen layout [show\|forget]` and the watcher `osyr screen layout watch` (`osyr/screenlayout.py`, ARCHITECTURE "The layout of the screens"). Tests: `tests/screenlayout_cases.py` |
| The windows of the last session open again at login, phase 1 (25 Dec; v0.75.0) | `osyr ui restore [on\|off\|status\|pause\|resume\|forget\|now]` and the watcher `osyr ui restore watch` (`osyr/restore.py`, ARCHITECTURE "The windows of the last session"): terminals and Falken's views; browsers restore themselves, other programs later. Tests: `tests/restore_cases.py`; `[session-restore]` in `tests/vm-checks.sh` (not run yet) |
| Hardware self-test | `osyr sys selftest` (and inside `osyr-diag`): CPU, GPU, screens, brightness, battery with wear, wifi, Bluetooth, sound (1 kHz tone through the speaker, looked for in what the microphone records, Goertzel), model and voice (espeak → whisper, timed) |
| Boot on the HP 15s | **Done** (29 Oct, USB, UEFI): self-test 10/10 without failures (iris, 2 screens, wifi, Bluetooth, battery, model, voice); two `osyr-diag` in `~/osyr-diag/` on the VPS. What came up and its fix, in "First boot on the HP" |
| Disk installer | `sudo osyr-install` from the USB (details in "Disk installer"). Built and tested in QEMU (`make test` 103/103, 30 Oct). HP 15-ba (BIOS): installed and **boots fine from the disk** (31 Oct) |

## v0.30.0 (OSYR, 4 Nov)

- `make test` on the first OSYR image: vm 135/135, native 16/18. The two failures were `memory-saved`/`memory-recalled`: asked "Recuerda que mi hermana se llama Ana", the 4B called `clipboard` (set) instead of `memory add` (in v0.28 it called `memory add` without text). **Fix**: a dedicated `remember` tool in `osyr-chat` with a required `text` (it runs `memory add`); `memory list|forget` stay in the `osyr` tool; the clipboard description says it is not for remembering. Native 18/18 after the fix.

## Image `a6ebbb8` published (31 Oct, afternoon)

- `make test` vm 122/122 with the `a6ebbb8` image (`DIRTY=no`). Published `osyr.img.xz` (sha256 `e5bdade088bf2196c057902884b4a02a05e01985ad7921db3d57d50214f31a9a`) and `osyr.ova` (sha256 `68bf9c59133d294e01d5b072ce296c0f6d8771005377da0bd385cfbd4cac1137`; its VMDK boots in QEMU in BIOS and UEFI). The `d6fd3fa` ones stay in `build/prev-d6fd3fa-*`.
- Carries everything from 31 Oct: browser, `osyr files`/`doc`, vision on demand, memory, backups, USB, `osyr-diskwatch`, installer with optional encryption, lock at 20 min, AI usage notice, `osyr-diag` privacy, help and `osyr-hwtest`.
- **v0.26.0** signed on `a6ebbb8` (the image commit) with its changelog entry; website published with v0.26.0; push of `main` and `v0.26.0` done.
- `publish.sh img vX.Y.Z` now makes the release: it signs the tag on the image commit (`release.sh` accepts the commit as a third argument), refuses if `web/changelog.html` lacks its entry or if the image is already another version, and pushes `main` and the tag before publishing (if that fails, it does not publish; it requires being on `main` with the image commit in it). `vbox` requires the image to already have a version. The website takes the version from the commit of the published image, not from HEAD.
- **Next**: the user boots it on the HP 15s and the HP 15-ba and runs `osyr-hwtest`; review their diags.

## Handover (29 Oct, night) — read first

Night session: first boots on the HP 15s (2019) and on the HP 15-ba (old), fixes and AI providers. Details in the sections "First boot on the HP 15s", "Old laptop" and "Firewall and AI providers".

- **Image published** (30 Oct, 08:01): commit `dbd89d6` (`DIRTY=no`), `make test` 92/92. Carries all the improvements from the night of the 29th to the 30th and, at 3 % battery without a charger, an on-screen and spoken warning and suspend after one minute (cancelled when plugged in). `https://ccmai.org/osyr/releases/osyr.img.xz`, sha256 `6d39e335d12eac0afea65a6e2124dcf63b2f78297ce2a703a2286cb441056097`. The previous ones stay in `build/osyr-d89c73c.img.xz` and `build/osyr-17h55.img.xz`.
- **Pending confirmation on the HP 15s with the new image**: beep and microphone (if they fail, the diag now brings `audio-codec.txt` and `audio-alsa.txt`), speed between messages (stable template), wifi from the agent (password without echo), screen lock, `/pair` with the ccmai.org server (first test with a real key). On the HP 15-ba: that sway starts (waits for udev in `osyr-session`).
- **VPS**: the receiver (`osyr-diag-receiver`) also serves the pairing (`/osyr-diag/pair`); since 4 Dec 2026 it runs from a copy in `/opt/osyr-diag/`, so after touching `diag-server.py` or `pair.html` install both again and restart it (the steps are at the top of `scripts/osyr-diag-receiver.service`). The Docker llama-server with Caddy (`llama-qwen`, `llama-proxy`, `webuillama.ccmai.org:8443`) belongs to the **llama-hardened** project: do not touch it or use its keys.
- **Next: disk installer** (decided with the user): wipes the whole disk, will be tested on the HP 15-ba (it has an old OSYR version that can be lost). Proposed design:
  - `osyr-install` (or `osyr sys install`) from the USB: picks the disk (never the USB's own), confirmation by typing the disk name, summary of what gets wiped.
  - GPT with a BIOS boot partition (GRUB i386-pc) + FAT ESP (GRUB EFI, kernel, `grub.cfg`), for BIOS and UEFI like the USB.
  - Root A and root B (ext4, same size as the USB's or larger): A is copied; B stays empty for the A/B update (done in v0.27 with GRUB, without RAUC). `grub.cfg` with the default slot in a GRUB environment variable, so A/B fits in later.
  - `/home` on LUKS2 (cryptsetup), unlocked at boot with systemd-cryptsetup (asks for the passphrase on tty1 before the session). The root is not encrypted: there is no initramfs.
  - Packages to review: `cryptsetup`, `BR2_PACKAGE_SYSTEMD_CRYPTSETUP` (or its equivalent in 2026.08), `dosfstools`, `e2fsprogs`, `gptfdisk`/`sfdisk`, kernel with `DM_CRYPT` and AES/XTS `=y`.
  - Test first in QEMU with an extra virtual disk (BIOS and UEFI), add it to `make test`, and only then on the laptop.
- **Push** only when the user asks (last: 30 Oct, `c516b26`).

## Disk installer (30 Oct)

`osyr-install` (Python, in the overlay). It runs from the USB and **wipes the whole disk**. Interactive: lists the disks (never the USB's, nor read-only ones or those under 24 GB), summary of what is there and what gets wiped, confirmation by typing the disk name, and the /home passphrase twice (min. 8; 12 and a strength rule, and a recovery key, from v0.60.0: see the v0.60.0 section). Without questions: `--disk /dev/sdX --confirm sdX --passphrase-file F` (plus `--recovery-key-file K` from v0.60.0); `--list [--json]`. On an already installed OSYR (`/etc/osyr/install.conf`) it refuses.

| Partition | Contents |
|---|---|
| sector 0 and gap up to 1 MiB | `boot.img` (440 bytes) and GRUB BIOS core, like the USB |
| 1, ESP FAT32 256 MiB | `EFI/BOOT/BOOTX64.EFI`, `osyr/grub/grub.cfg`, `osyr/grub/grubenv` (`slot=a`) |
| 2, root A ext4 | copy of the running system (bind of `/`, `cp -a`), without `/home` |
| 3, root B ext4 | empty, for A/B (milestone 4) |
| 4, LUKS2 → ext4 | `/home` copied from the USB; `crypttab` with `tries=0` (root is locked: emergency mode would be of no use) |

Roots of 1/8 of the disk, between 8 and 16 GiB. Everything is copied as is: password, language, wifi, providers and history stay the same.

Decisions:
- **MBR and not GPT** (a change from the handover design): it is the USB's scheme, which already boots in BIOS and UEFI on both laptops, and GRUB BIOS goes in the gap without patching sectors. Exactly four primaries; if more are needed (or disks > 2 TiB), move to GPT with a BIOS boot partition.
- The kernel does not go in the ESP: GRUB reads it from `/boot/bzImage` on the active root (`search --fs-uuid`), so an A/B update changes system and kernel at the same time. `root=PARTUUID=<signature>-02/03`.
- The disk has its own GRUB cores (`post-build.sh` → `/usr/lib/osyr/boot`, with `loadenv`), which look for `/osyr/grub/grub.cfg`: with the USB and the disk both plugged in, each one boots its own (the USB's looks for `/boot/grub/grub.cfg`).
- New packages: `cryptsetup` (systemd builds `systemd-cryptsetup` with it; forces a build from scratch) and `dosfstools` (`mkfs.vfat`). The kernel already had `DM_CRYPT` and XTS `=y`.
- The agent does not run it: it points to `sudo osyr-install` in a terminal.
- UEFI without an NVRAM entry (there is no `efibootmgr`): the fallback path `EFI/BOOT/BOOTX64.EFI` is used, which almost every firmware boots. The HP 15-ba was taken for a BIOS machine; it is UEFI and starts through this path (corrected on 4 Dec, "Old laptop").

Tested before building, on the VPS: installation onto a loop disk with the root of the `dbd89d6` image (without LUKS at boot, that image has no `systemd-cryptsetup`) and boot in QEMU in BIOS, in UEFI and with `slot=b`. Built from scratch with cryptsetup (30 Oct) and `make test` **103/103** (native 9, vm 83, install 11), not committed yet. Found by the test: the image does not ship `wipefs` (a util-linux option not enabled); it is not needed, `sfdisk --wipe always --wipe-partitions always` erases the old signatures (checked by reinstalling over an installation with LUKS). Full test in `make test-install` (the `install` phase of `make test`): installs from the USB in QEMU to a second disk, boots it in BIOS (wrong and right passphrase over the serial console) and in UEFI with the USB also connected.

## Night of 29 to 30 Oct: improvements on the `mejoras-termica-bateria-updates` branch

Done while the user slept, at their request, **outside the image published** that night (the `d89c73c` one). Each one with piece-by-piece tests and new checks in `make test`; the image with everything is built and tested after publishing the other one.

| Improvement | What it does |
|---|---|
| Temperature (6) | `osyr sys thermal` (coretemp/k10temp/zones, Intel throttling counters, frequency); self-test; bar `CPU 23% 71°C` (use of all cores since the last redraw, 4 Dec) / `HOT` / `THROTTLED`, warning at 95 °C; agent query |
| Battery profile (7) | `osyr-power.service` + udev rule: on battery, EPP `balance_power`, brightness ≤ 60 % (goes back when plugged in if it was not touched) and the model with half the threads (restarts llama-server only if it is idle; otherwise it retries after a minute). `/etc/osyr/power.conf`, `osyr sys power` |
| Update notice (8) | `osyr update code notify` + daily `osyr-update-check.timer`: notifies once per version, never installs; `AUTO_CHECK=no` |
| Reminders (4) | `osyr remind add/list/cancel`, user timers with absolute time, on-screen and spoken notice, `restore` on entering sway (reports the missed ones); the agent creates them without confirmation |
| Clipboard (5) and dictation (3) | Own packages `wl-clipboard` 2.3.0 and `wtype` 0.5. Agent `clipboard` tool (with a remote provider it asks before sending); dictation with Super+Ctrl+Space (`osyr-voice dictate`) |
| Swap in RAM | `osyr-zram.service`: zram of half the RAM (≤ 8 GiB), swappiness 150 |
| Fixed prompt processed in advance | `osyr-chat` processes system + tools in the background when it opens, while the user types: the first message processes ~15 tokens instead of ~900 (on the HP 15s, ~50 s less waiting). Saving it to disk so it survives reboots (restore: 10 ms) **does not work with the vision projector loaded**: llama.cpp b8117 answers 501 "not supported by multimodal", and in OSYR it always is. It stays attempted (`--slot-save-path`); it will work if a new llama.cpp version supports it or if vision is split off |
| Battery and memory | Remaining time in the bar; suspend at 3 % without a charger; `OOMScoreAdjust=500` on the model |
| Diag and tests | Diag with swap/zram, temperature, power and reminders. QEMU: end-to-end pairing and agent wifi with password without echo; native: llama-server as `osyr-llama` and the prompt cache |

**Status (30 Oct, 02:00)**: branch merged into `main` (fast-forward, no push). Image of `e1ca6cd` built and `make test` **92/92** (native + QEMU). **Not published**: the published one is still the `d89c73c` one. Found and fixed along the way: `osyr-zram.service` created a boot cycle with `tmp.mount` (systemd dropped the `/tmp` mount and then bluetooth.service mounted it on top of whatever was there); new test `boot-no-cycles`. The VM checks now run from a file with input from `/dev/null`.

Pending hardware test: all of the above. Decided with the user (30 Oct): suspend at 3 % with prior warning; dictation stays on Super+Ctrl+Space.

## Previous handover (29 Oct, end of the long session)

To pick up in a new session: read this section, the status table and `git log`.

- **Done and tested** (table above). Tests: `make test` (native phase: image binaries on the VPS; vm phase: QEMU). Last run before the final build: native 8/8, vm 40/43, and the 3 failures (`chpasswd` was missing from BusyBox; root checks) fixed in the next commit.
- **29 Oct, afternoon**: final build done (53 min). `make test`: native 8/8, vm 53/53 after fixing `osyr-firstboot` (`sudo -k -S`: with the password in the sudo cache, the password line reached `chpasswd` and the change failed if a language or time zone had been chosen first), `osyr bt` (without `/sys/class/bluetooth` it is `BT_NO_ADAPTER`, not a service down) and three tests (swayidle turns off the VM screen before the screenshot; the image does not ship `locale`; Bluetooth without an adapter).
- **Image for the HP published** (29 Oct, 17:55): `/var/www/ccmai.org/osyr/releases/osyr.img.xz` (+ `.sha256`), built from the commit with these fixes. The user tests it before going on with the improvements.
- **Unpublished**: (historical: superseded by the push of 30 Oct). Do not push or regenerate/publish the `.xz` unless the user asks. `osyr update code` on the HP will see nothing until there is a push and a signed release (`scripts/release.sh vX.Y.Z`, key `~/.ssh/osyr-release` on the VPS).
- **VPS**: `osyr-diag` receiver active (`osyr-diag-receiver`, Apache `/osyr-diag/` on ccmai.org; bundles in `/var/lib/osyr-diag` since 4 Dec 2026, before that in `~/osyr-diag/`). The VPS also runs another llama-server with Qwen3.6-35B (Qwen4-35B-A3B since 5 Dec 2026; Docker, `llama-qwen`, behind Caddy on :8443 with `X-API-Key`): do not use its key without permission.
- **Next step of milestone 0**: boot on the HP 15s, run `osyr-diag` (uploads self-test, screenshots and logs) and review here what arrives.
- **Decision with the user**: the "Proposed improvements" below (reviewed 4 Nov: most are done; the rest are in "Still open").

## First boot on the HP 15s (29 Oct, night)

HP Laptop 15s-fq1xxx, i5-1035G1 (Ice Lake, AVX-512), 7.5 GiB, ALC236 over classic HDA (the internal microphone is pin 0x12 of the codec, SOF is not needed). Model: 13.8-24 tok/s prompt and 3.5-4.1 tok/s generation with 4 threads.

| Finding | Cause | Fix (pending test on the HP) |
|---|---|---|
| No microphone (`WARN sound`; PipeWire without any source, nor input profile) | Buildroot runs `systemctl preset-all` and was also enabling the **system** services of PipeWire, pipewire-pulse and WirePlumber (user `pipewire`, without HOME): a second WirePlumber opened the card before osyr's | `disable` in `10-osyr.preset` |
| Every new message took 1-2 min before answering: llama-server reprocessed 1,600-2,200 tokens | The Qwen3.5 template only renders `<think></think>` in the answers after the last question; when another one arrives, the history changes and in a hybrid model the cache goes back to an old checkpoint or to zero | `osyr-llama` generates at startup a template with the block in every answer (`gguf.py template`). Measured on the VPS with the image binaries: from ~590 tokens reprocessed per message to ~21 |
| agetty on ttyS0 failing and restarting every 10 s (360 error lines in the journal) | `console=ttyS0` (for QEMU and tests) makes systemd put a getty on a serial port the laptop does not have | `ExecCondition` in `serial-getty@.service.d/osyr-uart.conf`: only if `/sys/class/tty/ttyS0/type` is not 0 |
| Bluetooth without audio (WirePlumber: "BlueZ SPA plugin is missing") | `pipewire.mk` only enables bluez5 with `BR2_PACKAGE_SBC` | `BR2_PACKAGE_SBC=y` |
| The agent could not connect the wifi: it asked for confirmation and then the password did not work; besides, it was visible while typing | The password went in the command the model writes (`--password <p>`): the user typed it in the chat in plain sight (and it stayed in the saved conversation) and the 4B model had to copy it, and the network name, character by character | `osyr-chat` intercepts `net wifi connect`: finds the network with a scan, asks for the password without echo (asking for it is already the confirmation; Enter cancels; up to 3 attempts) and the model never sees it. `net.py` accepts an approximate name if only one network matches ("livebox 6s f406") |
| The model only uses 4 of the 8 threads | `THREADS=auto` = physical cores | `-tb` (prompt) with all threads but one (`THREADS_BATCH` in `llama.conf`); generation stays at 4, because generation is limited by memory. The `osyr-diag` benchmark now uses a ~260-token prompt to also measure prompt reading |
| Clock 1 h ahead until NTP syncs (after 13 min, with the wifi) | The laptop has Windows: the RTC is in local time | Untouched: it is the usual dual boot issue. If it bothers, `timedatectl set-local-rtc 1` or set Windows to UTC |

Follow-up (same night): on the HP 15s **the beep could not be heard either** (the self-test said "output OK" anyway). In the diag PipeWire marked the headphones as connected and the speaker as unavailable; the kernel applies the generic HP fixup (`ALC269_FIXUP_HP_MUTE_LED`, the 86C9 does not have its own). Not confirmed whether it is due to the double PipeWire. `osyr-diag` now collects `audio-codec.txt` (pins and jack detection), `audio-alsa.txt` (`amixer contents`, audio processes with their uid, PipeWire system units).

Screen lock (swaylock) impossible to dismiss: it rejected every password. PAM checks the password with `unix_chkpwd`, which must be setuid root to read `/etc/shadow`, and in the image it was 0755 (post-build cannot set setuid). Fix: `board/osyr/permissions.txt` in `BR2_ROOTFS_DEVICE_TABLE` (4755). New test in QEMU: good password accepted and bad one rejected by `unix_chkpwd`, as swaylock does. In the meantime: Ctrl+Alt+F2 and `pkill swaylock`.

## Handover (30 Oct, afternoon) — read first

- **Disk installer done** (section "Disk installer"): commit `d6fd3fa` (pushed). `make test` 103/103 before the commit; with the `d6fd3fa` image (`DIRTY=no`) `make test-install` 11/11. Image ready in `build/osyr-d6fd3fa.img.xz`, sha256 `6a86b71c53164c3982fa95d77cd780d2aa7e2ca7be4a361ecd6fc5a7e133a4b8`; **published** (30 Oct, afternoon) at `https://ccmai.org/osyr/releases/osyr.img.xz`; the previous one (`dbd89d6`) stays in `build/osyr-dbd89d6.img.xz`. Publishing requires the user's explicit permission in the session (Claude Code's permission control stops it otherwise).
- The user tests it on both laptops (warning given: on the HP 15s it wipes Windows).
- More robust test: the login over the serial console waits up to 5 min (one run failed with 120 s: it coincides with the tty1 session starting without KVM).
- **Next**: image for the HP 15-ba with the installer and the midday fixes; there, `sudo osyr-install` onto the internal disk (BIOS), boot without the USB and with it plugged in.
- Hardware test: that the firmware boots the disk (BIOS: `boot.img` in the MBR; UEFI: fallback path), the `/home` passphrase on tty1 with the es keyboard, and the copy time.

## Full review with Fable (2 Nov) — published as v0.29.2 (image c7aa25c, .img.xz and .ova)

Four reviewers (Fable 5.1, read only) over the whole repo; every serious finding checked in the code before touching it. Fixed in four commits:

- **Security:** `osyr web` only opens `http(s)` (with `file://` the model read `~/.config/osyr/ai.json` without asking); `osyr-hwtest` no longer kills `swaylock` after 5 min (it unlocked without a password); `osyr` out of the `input` group; `diag.token` 640 `root:osyr` (`permissions.txt`, always exists, empty = no upload); the website and the README no longer promise "never your conversations" (`/report chats` sends them).
- **Updates:** live-reload restarts on anything it does not know (except `usr/bin`, `usr/lib/osyr`, `usr/share`, `etc/osyr`, `etc/swaylock`, `etc/xdg/foot`, `etc/sudoers.d`, `etc/pam.d`); enabled oneshots (`osyr-power`) are really relaunched; the chat applies what is pending by applied id (`$XDG_RUNTIME_DIR/osyr/session-applied`), also after updating from a terminal; `/update undo` towards a chat without `--continue` does not lose the window. A/B: `image confirm` requires sway running and `osyr-llama` not failing (up to 5 min counted from the login at tty1, waiting without limit for it; `Type=exec`; 45 s stable; since 9 Dec 2026, see ARCHITECTURE: an unkept trial, or one that never started, is announced and `image keep` retries it); `image rollback` asks for a token and keeps `code-commit`/backups of the slot it goes back to. `publish.sh` generates and verifies the manifest signature before publishing anything; order update → img → manifest. `post-build`: `DIRTY` counts untracked files and deletes `__pycache__`.
- **Installer and first boot:** `osyr-install` checks the space before wiping and stops if the disk is still in use after releasing it; Ctrl+C says whether the disk had already been wiped. `osyr-firstboot` writes the marker even if a step fails or takes long, and with `--force` asks for the current password.
- **Functionality:** reminders with `ExitType=cgroup` (the voice was cut off); suspend at 3 % with `sudo -n systemctl suspend` (`sudoers.d/osyr-power`: without polkit logind denies it, checked on systemd 258); the bar checks the remote provider every 5 min; `osyr-hwtest` reads the slot from `slots.running()`.
- **Tests:** web over HTTP on 127.0.0.1 and `file://` rejected; `no-input-group`, `suspend-allowed`, `diag-token-private`; image rollback with token.
- **Test on the HP:** suspend with a drained battery (or `sudo -n systemctl suspend` as osyr), a reminder that plays in full, sway and the keyboard without the `input` group.

**Pending from the review (not blocking):** all done on 3 Nov (following sections).

## Secrets off the command line (3 Nov) — for the next code release

Before, the wifi password went in `osyr net wifi connect --password` (the chat and first boot) and in `iwctl --passphrase`; a provider's key, in `osyr ai add --api-key`; the `osyr-diag` token, in the curl arguments. All of that shows up in `ps` and in `/proc/<pid>/cmdline` while it runs.

- **Wifi:** `--password-stdin` (the chat and `osyr-firstboot` send it over stdin) and, towards iwd, `net.iwctl_asking()`: **interactive** iwctl in a pseudo-terminal, it types `station <dev> connect "<ssid>"` and answers its "Passphrase:" prompt. Tested with iwd 3.12 in QEMU: iwctl only asks in interactive mode (with the command as arguments and without `--passphrase` it answers "Operation aborted") and only accepts the password **letter by letter** (all at once, "Operation aborted" even if it is right). It ends on seeing an iwctl error or the station connected, and exits with `quit`. The password is checked first (8 to 63 characters, or 64 hexadecimal).
- `--ask`: asks for the password even if the network is saved (the router's changed); the chat understands it and asks without echo. If the saved one still works, iwd connects with it and does not ask. `--password` still works (same path through iwctl), with a warning in the help. The hints no longer suggest `--password`.
- **`osyr ai add`:** `--api-key-stdin`; with no key and no terminal, the hint suggests typing it in a terminal or `osyr ai pair` (which already saved it without going through the command line).
- **`osyr-diag`:** the token goes in a headers file (`curl -H @file`, `mktemp`, deleted afterwards).
- Tested in QEMU with the v0.29.2 image and the new `osyr` package (`mac80211_hwsim` access point from `make test`): wrong → "Operation failed" with no saved profile; short → rejected; right → connects with an IP; saved network, `--ask` and `--password` → connect; a watcher over `/proc/*/cmdline` the whole time never saw the password. vm-checks: `wifi-*` over stdin, new `wifi-short-password` and `wifi-password-not-in-argv`.

## The small items from the review (3 Nov) — for the next code release

No new image except where marked. Tested on the host what can be (Python functions, manifest signing, shell loops); the rest, with `make test` before publishing.

- **Processes:** `voice.alive(pidfile, name)` only treats the pid as alive if `/proc/<pid>/cmdline` is that program (a dead chat that did not delete its pidfile left a pid the kernel can give to another process). The bar writes `osyr-status.pid` and is repainted through it; no more `pkill -f osyr-status`.
- **`slots.part()` without udev:** if there is no `/dev/disk/by-partuuid` (emergency mode, where `image fallback` runs), it looks for the MBR signature at byte 440 of each disk in `/sys/block`.
- `osyr disk list` does not crash if a USB was unplugged without ejecting (`disk_usage` → `?`). Automount label without ".", ".." or hidden names (with ".." the mount point ended up outside `/run/media/osyr`).
- `osyr-diag`: tar and gzip in two steps (with the pipe a tar failure went unseen), screenshots with spaces in the name, an empty `SEND_CHATS` in the user's file does not override the system one. `osyr-zram stop` never leaves the unit failed at shutdown.
- **Image:** kernel fragment without `MODULE_SIG=n` (lockdown selects it, it cannot be removed; commented); post-build also sets 0755 on `usr/lib/osyr/osyr-*`; wl-mirror selects wayland-protocols; sherpa-onnx explains why there are no `LICENSE_FILES` (the binary does not ship the texts). `download-model.sh` checks the sha256 of Qwen, mmproj and whisper (the ones from Hugging Face's `x-linked-etag`; the local ones match).
- **`osyr-update-check.service`** hardened: `ProtectSystem=strict` (writes only `/var/lib/osyr` and `/run/osyr-update`), `ProtectHome=read-only` (checks free space in `/home/.osyr-update`), no devices or kernel, minimal capabilities (switches to `osyr` to notify). vm-check `update-check-service` really starts the unit.
- **VPS:** `diag-server.py` purges `hits` and `last_by_ip`, deletes `.part` at startup and if the upload fails. Receiver restarted (3 Nov, with the rename).
- **Publishing:** `publish.sh vbox` refuses if the published `osyr.img.xz` is not the image commit; the website installs `web/assets` (the five logos on the front page, previously only on the server). The downloads page links the signed manifest, the `.sig`, `update-signers` and the `ssh-keygen -Y verify` command to check it.
- **Signature tests:** vm `image-bad-signature` (manifest signed by another key → "not signed by an OSYR release key"); install `update-image-tampered` (manifest altered after signing it with the good key → `image check` fails).
- **Docs:** README (v0.29.2, Piper, image A/B), ARCHITECTURE (own A/B without RAUC, whisper.cpp + Piper in the base, three fixed tools, USB image and .ova instead of ISO), this file (gate passed, "B empty").

## Code updates without rebooting (1 Nov) — v0.29.1 (code)

- The user: "can we avoid the reboots?". Image updates no (another root and another kernel: only by booting it; there is no hurry, it comes in at the next power-on). Code updates almost always: before, `apply`/`rollback` always flagged a reboot.
- **`osyr/live.py`**: `plan(files)` decides; `apply_system` (root) runs `daemon-reload`, `try-restart` of the affected services (llama and vision through `llama.conf`/`osyr-llama`; diskwatch through its script or the library, which imports `notify`; firewall through nftables; power; any changed unit) and restarts `systemd-resolved` if its configuration changes; it leaves in `/run/osyr/session-reload` what belongs to the session (`sway`: config, theme, `osyr-status` bar or the library; `idle`; `mako`; `chat`: the chat or the library). Only what is read at boot flags a reboot: `fstab`, `crypttab`, `modprobe.d`, getty, emergency, zram, presets, logind/journald/system.conf.
- **The chat** (`/update`, `/update undo`): if there is a reboot flag, it asks as before; if not, it applies the session items (`swaymsg reload` relaunches the bar; `osyr-idle` again; `makoctl reload`) and, if the chat changed, saves the conversation and relaunches itself in the same window with `--continue <conversation>` (without the intro; "the conversation goes on (N earlier questions)").
- The first time (v0.29.0 → v0.29.1) it still asks to reboot: the v0.29.0 updater decides that.
- Tests: on the host, `plan` with cases (real v0.28.1 → chat + DNS, no reboot; fstab → reboot) and the chat against `mock_openai` with a fake `sudo` that leaves the session flag (it relaunches, 1 conversation, "1 earlier questions"). New: native `chat-update-relaunches`, vm `update-no-reboot` (a new command: "Nothing to restart", no reboot flag).

## Natural voice: Piper with sherpa-onnx (1 Nov) — for v0.29

- The user: espeak sounds "like the 90s". Now **Piper** (VITS voices) with **sherpa-onnx 1.13.8**: `sherpa-onnx` package with the official binary of the release (like sof-bin; sha256 pinned), only `sherpa-onnx-offline-tts` and `libonnxruntime.so` in `/opt/sherpa-onnx` (~35 MB, RPATH `$ORIGIN/../lib`). Building it would download an already built onnxruntime in the middle of the build anyway. The 2.x series removed the built-in phonemizer (espeak-ng, GPL): with 2.x the phonemes would have to be passed in.
- **Voices** (`make model` → `models/piper/<language>/{model.onnx,tokens.txt,sid,MODEL_CARD}` and a single `espeak-ng-data`, ~430 MB; `post-build.sh` copies them to `/usr/share/osyr/models/piper`; since they are under `models/`, the small update does not download them again): es `sharvard` voice 2 and en `libritts_r` voice 0 (chosen by the user with samples on a private page); ca `upc_ona`, fr `siwis`, de `thorsten`, it `riccardo` (only x_low exists), pt `faber` (only pt_BR): the seven first-boot languages. **Licences**: the non-commercial ones are out (lessac and its fine-tunes amy and paola, ryan, hfc); the CC BY ones credited in the help ("Credits").
- **Speed** (VPS, 1 thread): the medium ones generate ~11× faster than real time; loading the model ~0.7 s. `voice.speak()` splits the text into sentences and `osyr-say-piper` generates the next one while the previous one plays: it starts speaking in ~1 s (2014: ~2–3 s). The "high" one (daniela) was 7× slower: discarded. Without a voice for the language, espeak as before. Process group, waiting for notices and silence while recording, unchanged.
- **First run of `make test` (154/159), three real failures**: (1) `sherpa-onnx` was not in the image: the `Makefile` did not reapply the defconfig when it changed (the `.config` rule only depended on the Buildroot Makefile); now it also depends on `configs/osyr_x86_64_defconfig`, and checked that every `=y` in the defconfig is in `.config`. (2) `image-manifest.py --update` failed with `espeak-ng-data` (hundreds of small files; `debugfs stat` gave no size for some): now only files of 1 MiB or more are removed from the small image, with the size from `ls -p`. (3) A v0.28 does not have the voices and its updater is "all or nothing": it would download the whole image (4.1 GB). `--keep PREFIX` (`OSYR_UPDATE_KEEP` in `publish.sh`) puts those files whole into the small image: for v0.29.0, `usr/share/osyr/models/piper` → 768 MB instead of 4.1 GB. From v0.30, without `--keep`. Also `memory-saved`/`memory-recalled`: the 4B called `memory add` twice without the text; it happened in v0.28 too: fixed in v0.30.0 with the `remember` tool (see "v0.30.0").
- **Second run: 170/170** (also `memory-*`: it was variability). **v0.29.0 published** (image `c56807c`): img 4.15 GB, `osyr-update.img.xz` 774 MB with `OSYR_UPDATE_KEEP=usr/share/osyr/models/piper` (MODELS without the voices), ova.
- The downloaded binary could not be run on the VPS (the permission control blocks it: external code); the speed was measured with the Python module of the same engine and the binary is tested inside the image: vm `voice-piper-es`/`voice-piper-en` (WAV of 1–10 s) and `voice-one-at-a-time` no longer depends on espeak. On the host, the pipeline with a fake synthesiser and player: order, overlap, cut-off and cleanup.

## No-warranty notice (1 Nov)

- Requested by the user: the usual notice that the software comes without warranty. Text (from the MIT licence, in plain words): "OSYR is provided "as is", without warranty of any kind: you use it at your own risk, and its authors are not liable for any damage or loss of data (MIT License)." On first boot, the chat (short version), the help (with the suggestion of `osyr backup run`), the website (about, downloads) and "MIT License · no warranty" in the footer of every page.
- The website, published. The system: on `main`, for the next code release.
- The user confirms that the 2014 one has v0.28.1: the image apply left the new slot with the latest signed code (`sync_code`), which is why `/update` said up to date.

## v0.28.0 and v0.28.1 published (1 Nov)

- **v0.28.0** (image `487191f`, `make test` 168/168): img 3.74 GB, `osyr-update.img.xz` 368 MB (models with the same sha256 as v0.27), signed manifest and ova (boots in BIOS and UEFI).
- **v0.28.1** (code, `dbf4d30`): chat log, `SEND_CHATS`/`/report chats` and `DNSSEC=no`. Simulated from v0.28.0 on a fake root: with local `main`, check/apply (5 files identical to HEAD)/rollback; with `release` against GitHub, `v0.28.1 (signed)`.
- **2014 (full v0.27, checked by the user: "system B image cce6839953", wifi on its own)**: `sudo osyr update code apply` (v0.28.1, brings the new updater) and then `/update` → small image. With `/update` directly, the v0.27 updater would download the whole one.

## More debugging: chat log, conversations in the report and DNS (1 Nov) — v0.28.1 (code)

- Reason: a `/report` from the 2014 one (v0.27) did not say what happened with `/look`: the chat left no trace. The user asked to be able to send the conversations and for more debugging.
- **`~/.local/state/osyr/chat.log`** (JSON lines, rotates at 512 KB into `.old`; `osyr-diag` already collects `*.log`): `start`/`switch` (provider, model, server, context; never the key), `reply` (seconds, tokens, prompt tokens, tools requested, empty answer), `error` (HTTP code and 300 characters of the reason, or the exception), `tool` (tool, first two words of the command, code and error), `look` (code, error or length of the answer, seconds), `unreachable`. Never the text of the conversation. Tested on the host against `mock_openai`.
- **`SEND_CHATS`** (off by default) in `/etc/osyr/diag.conf`, overridable by each user in `~/.config/osyr/diag.conf`; `osyr-diag --chats`/`--no-chats` for a single time; `/report chats` in the chat. The last 5 conversations of the last 7 days are sent (up to 2 MB) and it always says so. Help and assistant prompt updated. Tested on the host: default, user setting, `--chats`, and `--no-chats` wins over the setting.
- **`DNSSEC=no`** in `resolved.conf.d/10-osyr.conf`: in the report, ~1 min of "DNSSEC validation failed for ollama.com: no-signature" (16:58:40–16:59:32) while resolved was downgrading its mode with the router's DNS (fe80::1); during that time ollama.com did not resolve. Like Ubuntu and Fedora.

## Only one voice at a time and /look with remote models (1 Nov) — for v0.28

- **Overlapping voices** (the user, on the 2014 one): `speak()` only killed the `sh` of `espeak | pw-play` and the voice went on; and chat, reminders and battery did not know about each other. Now each voice is a process group recorded in `$XDG_RUNTIME_DIR/osyr/speaking`; a normal voice (chat answer) cuts all the groups (`killpg`); `wait=True` (reminders, battery) waits inside its own sh, up to 30 s, for the ones playing to finish. The outer sh leaves the voice in the background and exits: that way no zombies are left (with them `kill -0` treated the group as alive and the notices never played, seen in the test on the host). The text goes as an argument and through `printf`, never through the shell. Recording (Super+Space, `/voice`) silences the voice first.
- vm test `voice-one-at-a-time`; on the host with a fake espeak: cut-off, waiting in order for two notices and no stray processes.
- **/look with Ollama Cloud** (the user: deepseek v4.1 flash, "it doesn't seem to work"; without the exact message): with a remote provider `max_tokens` 2048 (the reasoning ones spent the 512 before answering); empty answer → clear message (`EmptyAnswer`, tells "only thought" apart from "does not see images"); the chat shows the reason for the server's HTTP error, not just the code. Pending: the user tries it and says what comes out.

## Problem description in `osyr-diag` (1 Nov) — for v0.28

- Requested by the user: whoever sends a diagnostic can tell what happened to them. With a terminal (`/report` in the chat, or `osyr-diag` by hand) it first asks "what happened?", over several lines until an empty one (Enter alone = skip), and warns not to type passwords. It goes into `description.txt`, the first thing to read in a diagnostic. `--message TEXT` to give it without asking; `--quick` (`osyr-hwtest`) does not ask.
- Tested on the host with a pty; vm `diag-description` with `--message`.

## Image update without downloading the models (1 Nov) — for v0.28

- The models are 3.3 GB of the 3.7 GB of `osyr.img.xz` and do not change between versions. `publish.sh img` also publishes **`osyr-update.img.xz`** (~370 MB): the root alone, with the data of `usr/share/osyr/models` zeroed (the files remain, with their size). `scripts/image-manifest.py --update` makes it without mounting anything: `debugfs dump_extents -l` gives the data blocks of each model (only the leaves, never the extent tree), their sha256 is computed by reading them and they are zeroed in the extracted partition; `e2fsck -fn` and the sha256 of each model against `build/output/target` check it.
- The signed manifest adds `UPDATE_IMAGE`, `UPDATE_SHA256`, `UPDATE_SIZE`, `UPDATE_ROOT_SHA256` and `MODELS=path:sha256:size,…`; the earlier fields remain (v0.27 downloads the whole image as before).
- The laptop (`plan()`): if every model in its root has the manifest's sha256, it downloads the small one, writes it and copies its models to the new slot (`copy_models`, checking the sha256 while copying); if any does not match (updated model), the whole image. `check` only looks at sizes (it is quick) to say how much it will download.
- Test: the first apply of `update_image_test` uses the small one (`update-image-small`, `update-image-models`: sha256 of the models in B); the second, with a manifest without the small one, the whole one (`update-image-full`).

## Image update: A/B slots (1 Nov) — v0.27.0

- **`osyr update image check|apply|rollback|status|confirm|fallback`** (`osyr/image.py`, `osyr/slots.py`): downloads `osyr.img.xz` (curl with `-C -` to `/home/.osyr-update`), verifies the signed manifest (`osyr.img.xz.manifest` + `.sig`, `ssh-keygen -Y` in the `osyr-image` namespace, same signers as the code) and the sha256 of the xz, writes the root into the free slot (vda2 ↔ vda3) and checks its sha256; then `e2fsck`, new UUID and label, and `resize2fs`. Only later versions (git ancestry in the `update.fetch()` clone).
- **What moves to the new slot** (`migrate`): accounts and passwords (merge of passwd/shadow/group), locale, keyboard, hostname, machine-id, time zone, crypttab, install.conf, the machine's SSH keys, wifi (iwd), Bluetooth, systemd time and brightness, linger; `/etc/osyr` with a three-way merge (what the person changed stays; if it clashes with the new one, the new one goes to `.osyr-new`); the `/home` line of fstab. Then `update code apply` against the new root (`OSYR_UPDATE_ROOT`) so that it ends up on the announced commit.
- **Boot**: `grub.cfg` with `grubenv` (`slot`, `try`). The new slot boots once on trial (`try`, GRUB clears it with `save_env`); if it does not reach `multi-user` (`osyr-boot-ok.service` confirms it) or enters emergency mode (`osyr-fallback.conf`), the next boot goes back to the previous one. "OSYR (previous version)" entry in the menu; `panic=10` so that a broken kernel reboots by itself.
- Chat: `/update` uses `osyr update apply` (image if there is a new version and the system is installed; otherwise, code) and `/update undo` (code first, then the image). The daily notice checks the image first.
- Publishing: `scripts/image-manifest.py`, and `publish.sh img` publishes the manifest next to the image (also `publish.sh manifest`). Defconfig: `resize2fs`.
- **From an installed v0.26**: `/update` (code v0.27.0, brings the new updater) → reboot → `/update` again (v0.27 image in slot B, with the state). v0.26 already has `xzcat`, `ssh-keygen`, `tune2fs`, `e2fsck` and GRUB's `loadenv`; it does not have `resize2fs` (the new root fits as is; it grows in the next image).
- New test `update_image_test` in `tests/run.py install` (unencrypted disk): apply → boots B with the changed password, a wifi network and `CTX=8192` → `slot=b`, empty `try=` → rollback to vda2 → a B without `bzImage` goes back to vda2 by itself. First run: the test itself wrote its configuration wrong (`… | echo osyr2 | sudo tee` → tee received the password); fixed with `sudo sh -c`.
- **Bug found by the test**: `rollback` from B gave `INTERNAL_ERROR`: the git clone (`/var/lib/osyr/src`, on the root) did not move to the new slot and the `/etc/osyr` merge needs it. Now `migrate` copies it (8 MB); if it is missing, it is downloaded, and without a network the other slot keeps its `/etc/osyr`. A git `RuntimeError` no longer escapes in apply or rollback.
- Two other failures were in the test itself: `echo osyr | sudo -S chpasswd` gave chpasswd the sudo password (it never changed) and everything went through the sudo cache until it expired during the apply; now `sudo sh -c 'echo osyr:osyr2 | chpasswd'` and `sudo -k`. The console of each reboot is saved in `update-image-rebootN.txt`.
- Others in this image: HTTPS in the browser, first-boot wifi (`a9b05e9`), ccache at 20G.
- **v0.27.0 published** (1 Nov): signed tag on `cce6839`, img + signed manifest + ova (boots in BIOS and UEFI). `make test` 162/163: the only failure, `vision-on-demand`, is a timing one without KVM (the server finished loading at 300 s; `vision-server-up`, right after, passes; it passed in the previous run). Pending: test on the 2014 one the path v0.26 → `/update` (code) → reboot → `/update` (image).

## v0.26.1: first code update published (1 Nov)

- Signed tag `v0.26.1` on `770d444`, pushed to GitHub. No image: 10 overlay files (chat, ai, pair, net, update, diag, firstboot, hwtest, sys, help); the browser HTTPS (defconfig) waits for the next image and `check` warns about it.
- Simulated on the VPS as a v0.26.0 laptop (`v0.26.0` overlay on a fake root, `OSYR_UPDATE_ROOT`/`OSYR_UPDATE_STATE`, against GitHub): `check` sees `v0.26.1 (signed)` and the 10 files; `apply` leaves them identical to HEAD; with the new code `check` says up to date and `rollback` brings back v0.26.0.
- On the 2014 one (v0.26.0 installed today): `sudo osyr update code apply` and reboot; from there on, `/update`.

## Less terminal for those who cannot use one (1 Nov)

- **`/update`** and **`/update undo`** in the chat: `sudo osyr update code apply|rollback` in the same window (shows the changes and asks). If the installed version changed (`/var/lib/osyr/code-commit`), it offers to restart the computer (`Restart now?`). The daily notice says "Type /update in the OSYR chat"; if `llama.conf` or `osyr-llama` changes, `apply` restarts `osyr-llama` itself; the hints say "Restart the computer" instead of "log out and back in". The agent no longer has `update code check` (it needs root: it always gave `NEEDS_ROOT`); it suggests `/update`.
- **`/report`**: `osyr-diag` in the same window; the agent suggests it when it cannot solve a problem (it does not launch it: it takes data off the machine).
- `/pair` from the agent: the hint no longer sends you to the terminal. After `/pair` or `osyr ai use` it no longer says "Restart the chat": the chat follows the active provider before each message (also if it was changed from another terminal).
- Help: "Useful commands" says that almost everything can be asked of the assistant; `/update`, `/report` in the chat table.
- The clipboard no longer brings the chat down without `wl-paste` (happened in the native test: the model chose the clipboard instead of memory; a one-off, two more runs 17/17).
- **Pairing**: the "ccmai.org server" provider removed from the page (the user's decision: they set up their server by hand). In "Other" there is an optional context field (the `-c`), which reaches the laptop. `osyr-diag-receiver` restarted on the VPS (3 Nov).
- **Usage notice**: it now says that OSYR is in development and can make mistakes, and so can its AI (chat, first boot, help and website).
- Wifi not showing up at first boot: the user saw it again on the 2014 one with v0.26; the fix (`a9b05e9`) is later than v0.26, it goes in the next image.
- `tests/run.py native` 17/17 (new: `chat-install-runs-installer`, `chat-update-runs-update`, `chat-report-runs-diag`).

## HTTPS in the browser (1 Nov)

- **Bug** (the user, on hardware, 31 Oct): cog did not open https pages ("TLS support is not available"). `libsoup3` without `BR2_PACKAGE_LIBSOUP3_SSL`: without `glib-networking` there is no GIO TLS module (`/usr/lib/gio/modules` did not even exist). Only http and file opened.
- **Why the tests did not catch it**: `web-*` uses `file://` pages, and `hwtest-web-open` opens `https://ccmai.org/osyr/` but gave OK with any text, and the error page also has text. Now it requires the text to say "OSYR" (with `OSYR_HWTEST_URL`, any text is enough).
- **Fix**: `BR2_PACKAGE_LIBSOUP3_SSL=y` → glib-networking + gnutls + p11-kit (trust in `/etc/ssl/certs/ca-certificates.crt`). Checked in `.config` after applying the defconfig. **It enables gnutls and p11-kit, which change packages already built** (ffmpeg moves to `--enable-gnutls`, systemd to `-Dp11kit=enabled`): the next image, with `make clean all`. Built and tested: `hwtest-web-open` passes against https://ccmai.org/osyr/ in v0.30.0 (test-vm 135/135).

## /install in the chat (1 Nov)

- Many people will not know how to use a terminal: `/install` in the chat launches `sudo osyr-install` in the same window (like `/pair`); password, disk, confirmation and encryption are answered there. If `/etc/osyr/install.conf` exists (already installed) it says so and does not launch it. The agent never runs it: the prompt tells it to suggest `/install` (wiping a disk is the person's decision, and a 4B can misread "install the browser"). Help (`/help`, `help.md`) updated.
- Native test `chat-install-runs-installer` (with a fake `sudo`); `tests/run.py native` 15/15.

## Provider context behind a proxy (1 Nov)

- **Bug**: with a llama-server behind a proxy that only exposes `/v1` (the ccmai.org one: Caddy does not let `/props` through), `detect_context` took `meta.n_ctx_train` from `/v1/models` (262144 in Qwen3.6-35B) as the real context; the server runs with `-c 32768` and long conversations would have failed. `/pair` left it like that with no way to correct it.
- **Fix**: the training context (`ai.TRAINING`) is no longer taken as valid: `osyr ai add` asks for it (or `AI_NEEDS_CONTEXT` with `model_max` if not interactive) and `osyr ai use --model` does not apply it. The pairing page sends `context` if known (optional field in "Other") and `diag-server.py` lets it through (integer 1024–10M); `pair.py` uses it instead of detecting it.
- Backwards compatible: v0.26 ignores the pairing `context`. For an already installed v0.26: `sed -i 's/262144/32768/' ~/.config/osyr/ai.json`.
- Tested on the host: new mock `train-ctx` (without `--context` → `AI_NEEDS_CONTEXT`, interactive asks, with `--context` it is fine; `ctx-in-models` still detects), against the real server (`AI_NEEDS_CONTEXT` without `--context`, 32768 with it) and end-to-end pairing with a local `diag-server.py` (`context=4096` arrives). vm `ai-pair-flow` now checks the received context. `make test` passed with the v0.30.0 image and `osyr-diag-receiver` was restarted (3 Nov), so the published page carries the context.

## Agent browser, files and searchable help (31 Oct)

- **Browser** (improvement 13, decided with the user: WPE WebKit + cog, no Firefox; no DRM, so no Netflix/Spotify): `BR2_PACKAGE_WPEWEBKIT` (sandbox, multimedia with GStreamer and gst1-libav, WebDriver) and `COG` (Wayland); sound through `pulsesink` to pipewire-pulse. `osyr web open|read|go|click|fill|back|status|close` speaks WebDriver with `WPEWebDriver` (127.0.0.1:4445), which launches `cog --automation`; the page is read as text (2,200 characters) and a numbered list of links, buttons and fields. Navigating and reading do not ask; `click` and `fill` do; `fill` refuses passwords and cards (`WEB_SENSITIVE_FIELD`). Super+O (`osyr-web-prompt`, with wmenu) opens an address or searches (DuckDuckGo); cog windows go to workspace 2 in tabs. No address bar on purpose. Built (the binary is called `WPEWebDriver`, confirmed). **Pending check with the image**: the `wpe:browserOptions` capability, cog's `app_id`, that cookies persist in automation mode and that WebKit draws with llvmpipe in QEMU. Tests in `vm-checks.sh` (`web-*`) with a local page. (Since the `superO` branch, Super+O opens the Falken browser with `osyr browser open`, not this one.)
- **`osyr files find|list|read`** (improvement 1, and 7: summarise or translate a file): read only; home folder, mounted disks, `/tmp`; never `~/.config/osyr`, `~/.ssh`, `~/.gnupg`...; reads in chunks of 3,000 characters; PDF with `pdftotext` (poppler, added to the defconfig, goes into the next build). With a remote provider, the chat asks before sending the content.
- **`osyr doc <words>`** (improvement 3): sections of `help.md` by similarity; the agent prompt tells it to use it before explaining how to do something.
- Tool output the model sees: from 2,000 to 4,000 characters (~1,000 tokens, as ARCHITECTURE says). Fixed agent prompt: ~960 tokens.

## Vision on demand, memory and backups (31 Oct)

- **Vision only when used** (improvement 10, and with it 9): `VISION=ondemand` in `llama.conf` (default). The agent server starts without `--mmproj`, so it uses ~700 MB less and llama.cpp does save the fixed prompt to disk (with the projector it gave 501). `/look` asks `127.0.0.1:8084`: `osyr-llama-vision-proxy.socket` → `systemd-socket-proxyd --exit-idle-time=10min` → `osyr-llama-vision.service` (`osyr-llama vision`, 8085, ctx 8K, `StopWhenUnneeded`; it only counts as active when `/health` answers). The model is mmapped: both processes share its pages. `look.py` checks `/props` (`modalities.vision`) and, if the agent's server already has vision (`VISION=always`), asks it as before. The automatic context still counts the projector, so that both fit. Tests: native with two servers (`native-vision-server`, `look-sees-screen`, `prefix-saved-to-disk`); vm `llama-no-mmproj`, `vision-socket`, `vision-on-demand`, `vision-server-up`.
- **User memory** (improvement 4): `osyr memory list|add|forget <n|all>`, in `~/.local/share/osyr/memory.json` (0600); max. 30 notes of 200 characters. It refuses to save passwords, PINs, keys and card numbers (`MEMORY_SENSITIVE`). The chat adds the notes to the system prompt **on every request and only with the local model**: they are not sent to a remote provider; what is saved applies from the next message. `add` and `list` do not ask; `forget` does. Native test `memory-saved` / `memory-recalled` (two conversations).
- **Backups** (improvement 15): `osyr backup run|restore <disk>`, `osyr backup status`. rsync (added to the defconfig) in the background to `<disk>/OSYR-backup/<user>`, notifies when done; `-rt --modify-window=2` on FAT/exFAT/NTFS, `-a` on the rest. Without `.cache`, the trash or the folders with keys (the `osyr files` ones, `--delete-excluded`); warns if `/home` is encrypted (the backup is not). `restore` without deleting and with `--update`. The agent: `status` without asking, `run`/`restore` ask. vm test `backup-run` on the virtual pendrive.
- **Encrypted backups** (11 Dec 2026, [BACKUP-PLAN.md](BACKUP-PLAN.md); replaces the rsync copy above): `osyr backup now|list|files|status|verify|restore|forget|schedule|key show|enter` (`run` kept as another name for `now`). The whole home, AES-256-GCM under a 256-bit secret written as a 56-character recovery phrase; packs of deduplicated pieces, a local cache so unchanged files are not read, everything written read back before the backup counts as done. Restore asks its own question and moves what differs aside. The chat: `status|list|files` without asking; `restore|forget|schedule` their own question, never "always"; `key` refused. `tests/backup_cases.py` (100 cases, a full restore round trip in a second home); bench families `backup-*`. The server (osyr-sync space): plan only (BACKUP-PLAN 8).

## Extended guided test: browser, vision and USB on the laptop (31 Oct)

- `osyr-hwtest` (about 10 min) adds what QEMU cannot confirm. **Browser** (`web`): opens `https://ccmai.org/osyr/` and measures the time; `web-window` checks in sway cog's `app_id` and the workspace (2): one browser window on show there and the others in the scratchpad (before the tab bar of 20 Dec 2026 it checked sway's tabbed layout), and `web-cross-site` that a page going to another site, back and there again still shows each page; `web-cookie` sets a cookie, closes cog, opens it again and checks whether it is still there (if not, logged-in sessions do not last: warning; in QEMU they are lost, because cog in automation mode does not save cookies to disk); `web-codecs` (`canPlayType` of H.264, VP9, AV1, AAC, Opus and MediaSource); `web-video` and `web-audio` with a WebM VP8 video and a WAV tone generated by the image's ffmpeg, served by a local HTTP server (with `file://` the video gave "not supported": in QEMU, `err 4` and `NotSupportedError`), the sound with the person's own click on "Play sound" (below); it asks whether it is seen and heard. The page is read again until the video is 1 s in (up to 30 s, `MEDIA_WAIT`) and until the page reports the sound (up to 90 s for the click, `CLICK_WAIT`, then 20 s, `SOUND_WAIT`; `AUDIO blocked` fails at once), because a slow machine starts WebKit's media pipeline in seconds (16 Dec 2026); each detail holds the page's words on one line. **Vision** (`vision`): two `osyr ai look` (cold, it starts the vision server; warm, it is already up), memory of the vision server and free memory, that the agent model keeps answering, and asks whether the description is right. **USB** (`usb`): `osyr-diskwatch` active, asks to plug in a pendrive, waits for the mount (30 s), writes and deletes a file, asks about the notice and ejects it.
- In QEMU, `vm-checks.sh` runs `osyr-hwtest --auto --only web,usb` (`hwtest-web-open`, `-video`, `-audio`, `-diskwatch`); window, cookies and codecs are only noted (`INFO` in `vm-checks.txt`).

## USB and external disks, disk error notices (31 Oct)

- **Automount** (improvement 16): rule `90-osyr-automount.rules` (USB and SD) → `osyr-automount@<partition>.service` (root) → `/run/media/osyr/<label>`, owned by the user (FAT/exFAT/NTFS with `uid`), `nosuid,nodev,noexec`; on-screen notice. Never the system disk (the one with `/` or `/home`, also behind LUKS); LUKS ones are not opened (notice). `osyr disk list|eject <name>`: ejecting uses `sudo -n` with a rule only for `osyr-automount eject` (`/etc/sudoers.d/osyr-disk`; post-build sets 0440 on all of `sudoers.d`). Tested in QEMU with a virtual FAT pendrive (`qemu-xhci` + `usb-storage`).
- **`osyr-diskwatch.service`** (improvement 22): follows the kernel log and reports disk/USB errors, at most once every 10 min per device.

## Installer and screen lock (31 Oct)

- `osyr-install`: **optional encryption** (asks "Encrypt them? [Y/n]"; `--no-encrypt` without questions; `ENCRYPTED=yes|no` in `install.conf`, no `crypttab` and `/home` by UUID if not encrypted). The passphrase is typed with asterisks (`osyr.term.read_password`, shared with `osyr-firstboot`). During the copy it creates `/run/osyr/no-idle` and `osyr-idle` neither locks nor turns off the screen (suspected cause of the black screen on the HP 15-ba at the end). New test in `make test-install`: a second `--no-encrypt` installation over the encrypted one, boots without a passphrase.
- Idle lock: **20 min** by default (before, 5), screen off 5 min later. `osyr ui lock [minutes|off]` (the agent too) saves `~/.config/osyr/idle.conf` and relaunches swayidle through `osyr-idle`. Tests in `vm-checks.sh`.

## AI usage notice (31 Oct)

The AI can make mistakes: check before confirming; no sensitive data or sensitive operations (banking, payments, important files); with a remote provider, what you type goes to that provider. On first boot (once, with Enter; the `firstboot-password` test expects it), at every chat start (dim line), in the help (and `help.html`) and on the website (front page, about, downloads; published). Not built into an image yet.

## Diags of 31 Oct (night) and wifi at first boot

- Two diags arrived (21:37 and 21:45), **both from VirtualBox** (i5-1035G1, 4 threads, BIOS): 9/11, no failed services. Model ~11 tok/s reading and ~2.2 tok/s generation; voice 13 s. Neither has `hwtest.txt` (`osyr-hwtest` was not run). **No diag has arrived from the HP 15-ba.**
- Sound FAIL in VirtualBox: the microphone records nothing (in VirtualBox audio input is disabled by default; not an OSYR issue).
- **Fixed**: Bluetooth gave FAIL ("service not running") without an adapter; without `/sys/class/bluetooth` systemd does not even start the service. Now WARN "no Bluetooth adapter", as `osyr bt` already did.
- **Fixed**: the diag did not say which image it came from. Now it brings `build-info.txt` (`/etc/osyr/build-info` and the `code-commit` applied with `osyr update code`).
- **Wifi at first boot on the HP 15-ba** (reported by the user): `osyr-firstboot` found no networks and `osyr net` later did. `net.scan()` waited 0.5 s and considered the scan finished if `Scanning` was not true, and at most 10 s. On that machine the station appears late, iwd is busy with its autoconnect scan (`Scan` answers Busy) and the full scan is slow. Now it waits until there is a station and no scan in progress, requests the scan, waits for it to start (3 s) and to finish (30 s) and, if it comes out empty, repeats it once. Tested with a simulated iwd (station after 2 s, Busy until 5 s, 12 s scan): before it returned empty and now it finds the network. Pending: confirm it on the HP 15-ba with the next image.

## Guided hardware test: `osyr-hwtest` (31 Oct)

To check on the laptops everything pending without going item by item. Unattended: boot (BIOS/UEFI, USB or disk, slot, encrypted `/home`), boot time and model load time, failed or restarting services, disk/USB errors in the kernel, zram, firewall, update timer, full self-test, model with two messages in a row (speed, and that the second does not reread everything: < 100 tokens), temperature and throttling while it works, clipboard, 1-min reminder, Bluetooth scan, internet, pairing server and `osyr update code check`. With a person (y/n, Enter skips): disk passphrase at boot, whether the beep and the reminder were heard, unplugging and plugging in the charger (battery profile), locking and unlocking the screen, dictating "hello computer" into the terminal itself. It saves `~/.local/state/osyr/hwtest/last.{txt,json}` and offers `osyr-diag --no-screenshots --quick` (`--quick`: without repeating the self-test or the model measurement; the diag always includes the last result). `--auto` without questions, `--only`, `--list`. Tests: native `hwtest-model` against the image's llama-server; vm `hwtest-auto` and `diag-quick-hwtest`. Not built into an image yet.

## Website visibility (31 Oct)
Following `~/ccmai-hub/VISIBILITY.md`. `render-web.py` (`social_meta`) adds to each page `canonical`, Open Graph (with `og:site_name`) and `twitter:card`, taken from its `<title>` and its `description`; the image is `web/og.png` (1200×630, PNG because social networks do not show SVG; generated by `scripts/make-og.py` from the real screenshot in `tests/data`) and `publish.sh web` installs it. The footer of every page links to ccmai.org, kai, miuzika and falken. GitHub: homepage, description and topics set (`gh` installed on the VPS; it uses the token from `~/.git-credentials` with `GH_TOKEN`). Published; checked with the Twitterbot and LinkedInBot user agents (tags on all 6 pages, `og.png` served as `image/png`).

## Publishing and website (30 Oct, night)

- **v0.25.0** signed and pushed (the numbering continues from the previous system's, the user's decision). Since `d6fd3fa` nothing in the system changes: machines with that image see it as up to date.
- `scripts/publish.sh img|vbox|web [preview]`: `img` publishes `osyr.img.xz`; **the user is notified** and then `vbox` publishes `osyr.ova` (VBoxManage converts; its VMDK is booted in QEMU in BIOS and UEFI before publishing, the VPS has no VT-x). Both regenerate the website at the end. Both from `d6fd3fa` published.
- The website lives in `web/` as templates (`@VERSION@`, `@IMG_SHA@`...) that `scripts/render-web.py` fills in with what was actually published. Front page with the two downloads, what OSYR does and requirements; `releases/` with sha256 and instructions (USB, boot, `osyr-install`); new changelog (v0.25.0). Live at ccmai.org/osyr since then (v0.30.0 on 4 Nov).
- From the HP 15-ba (2014) with the `d6fd3fa` image: the installation went fine, but at the end the screen stayed black and it had to be powered off with the button. Suspicion: swayidle locks and turns off the screen during the copy (long on that machine) and radeon does not come back. The diag did not arrive (no upload since 10:58). Requested by the user: **optional encryption** in the installer.
- **`osyr-diag` privacy** (on `main`, for the next image): it never carried conversations, keys or wifi passwords (also checked in the real journal: llama-server only logs metadata). Now it asks before including the last 3 screenshots (default no; without a terminal, no; `--screenshots` / `--no-screenshots`) and of the reminders it only sends how many there are. New tests in `vm-checks.sh`. The website says what the report contains.
- **Help** (on `main`): `/usr/share/osyr/help.md` is the single source; `osyr-help` shows it in the terminal (Super+F1, in `less`), the chat's `/help` and the agent refer to it, and `render-web.py` generates `https://ccmai.org/osyr/help.html` (published). Locked or black screen, shortcuts, chat and CLI commands. Added Super+Shift+arrows (the help listed them and they did not exist).
- **Update notices checked** with the published image (`d6fd3fa`) in QEMU: against GitHub it sees `v0.25.0 (signed)` and is up to date; against a local copy with a `v0.25.1` signed with the real key (never pushed) it notifies once ("OSYR update available", 5 files, no new image), not the second time, and the timer is active. The `make test` tests only covered the unsigned channel.
- README in English (the user's request), pushed.
- **For the next image**: installer (optional encryption; no locking or screen-off during the copy, to be confirmed with a diag from the HP 15-ba) + `osyr-diag` privacy + help (Super+F1).

## Handover (30 Oct, midday) — read first

- **Image published**: the `dbd89d6` one (see "Handover (29 Oct, night)" below). What comes after it on `main` goes in the next image, not built yet.
- **HP 15s (2019)**: the user uses it for work; no testing on it for now. Hardware tests are done on the **HP 15-ba**.
- **Diag from the HP 15-ba with the `dbd89d6` image** (`~/osyr-diag/20261030-105817-osyr-0d6745.tar.gz`): self-test 11/11. sway starts with radeonsi (the udev wait fix confirmed), sound and microphone fine, wifi fine. Findings:
  - Model: ~3 tok/s reading and ~1.1 tok/s generation (`ivybridge` variant, no AVX2). **Hardware limit documented** in `ARCHITECTURE.md` ("Target hardware"): on this machine, remote provider. No small model is added (the user's decision).
  - A `/look` (596 tokens) in the single slot wiped the chat prompt already processed: the next message reprocessed 985 tokens (5.5 min). **Fixed**: `osyr-llama` with `-np 2 --kv-unified` (each slot can use the whole context, same memory; only the recurrent state, ~50 MB, is duplicated); the chat goes to slot 0 (`SLOT` in `osyr-chat`), `/look` and the diag benchmark to slot 1. Native test `prefix-warm` with an intermediate request to slot 1; checked that it fails (956 tokens) if it goes to slot 0.
  - `systemd-networkd-wait-online` failed: `osyr-update-check.service` pulled it in, and it waits for every interface (also the Ethernet without a cable). **Fixed**: the service no longer depends on `network-online.target`; without a network, `osyr update code notify` gives `UPDATE_CHECK_SKIPPED` (does not fail) and tries again the next day.
  - Battery: `BAT1 (battery absent)`, dead or removed: the battery functions cannot be tested on this machine.
  - The USB disappeared for an instant after 2 min (`Medium not present`, 4 reads with errors) and recovered: contact or pendrive. Keep an eye on it.
  - The model takes 2.5 min to load from the USB.
- **The agent made up how to install OSYR to disk**: the installer does not exist yet. Fixed in the `osyr-chat` system prompt: if something is not among its tools' commands, it says so instead of inventing steps; and the installer "is not available yet". When it exists, update that sentence and add the command to `TOOLS`.
- **Next**: the disk installer (design in "Handover (29 Oct, night)"), tested in QEMU and then on the HP 15-ba. Next image: installer + the fixes above.
- **Push**: done (30 Oct, `c516b26`). There is no `~/.gitconfig`: the credential store has to be given, `git -c credential.helper=store push origin main`; and the identity, `git -c user.name="Your Name" -c user.email=ccarrillomanzanares@gmail.com commit ...`.

## Old laptop: HP 15-ba (29 Oct, night)

HP Notebook, board 82F6, AMD A8-7410 (Mullins, Radeon R5, `radeon`), 6.7 GiB, BIOS (no UEFI), RTL8723BE wifi. (**Correction, 4 Dec:** its firmware is UEFI. Its five reports since 4 Nov all show `efi: EFI v2.5 by INSYDE Corp.` and "Secure boot disabled"; firmware F.25 of 2017. It announces a TPM 2.0 (ACPI `TPM2` table) that the kernel does not get to use: `tpm_crb MSFT0101:00: ... can't request region`, error -16. The processor has AES (`aes`, no `sha_ni`, no `avx2`); the disk is a 120 GB SATA SSD.) Sound with microphone fine; voice: 56 s for 1.3 s of speech (the model was still loading).

| Finding | Cause | Fix (pending test) |
|---|---|---|
| sway does not start: "Could not take device: No such device", "Found 0 GPUs" | Race: autologin launches sway at 10.8 s and radeon finishes at 12.8 s; udev still had a busy queue (it loaded `amdgpu` at 27 s, slow CPU and USB) and `/dev/dri/card0` was still `root:root 0600`, with no seat. The GPU probe could not open the render node either and forced pixman | `osyr-session` waits for `udevadm settle` (up to 45 s, with an on-screen notice) and, if sway exits with "Found 0 GPUs", waits again and retries from the start with the GPU probe |

## Firewall and AI providers (29 Oct, night)

- **Firewall** (`osyr-firewall.service`, `/etc/nftables.conf`): own table `inet osyr`; everything goes out, only established/related, loopback, ICMP/ICMPv6 and DHCP come in. Starts before the network. Local rules in `/etc/nftables.d/*.nft` (e.g. SSH). Tests: `drop` policy loaded and reload without duplicating.
- **Choosing a model**: `osyr ai models [provider]` and `osyr ai use <provider> --model <id>` (recomputes the context). In the chat: `/ai`, `/ai <name> [model]`, and the chat switches provider only if the active one changes (also if the agent changes it).
- **Pairing** (`osyr ai pair`, `/pair` in the chat): the laptop generates an RSA-3072 key in `XDG_RUNTIME_DIR`, asks the VPS for a code and shows a URL and QR code (`qrencode`). At `https://ccmai.org/osyr-diag/pair` (phone or PC) you pick the provider and paste the key; the browser encrypts it with WebCrypto (RSA-OAEP SHA-256) and the VPS only keeps ciphertext, in memory, for 10 min, and deletes it on delivery. The laptop decrypts with `openssl`, shows what it received, asks for a name and model and confirms before using it. Server: `scripts/diag-server.py` + `scripts/pair.html` (per-IP limits with the real IP, the last one in `X-Forwarded-For`). Tested end to end against the real server with a simulated provider.
- Providers on the page: the ccmai.org server (llama-hardened, `https://webuillama.ccmai.org:8443/v1`, `X-API-Key`; it is another project: OSYR only uses it, does not touch it), OpenAI, Anthropic, Gemini, Ollama Cloud (`https://ollama.com/v1`; its `/v1/models` does not give the context: `detect_context` gets it from `/api/show`, which also works for a local Ollama), OpenRouter and any compatible one. Only the path and the format are tested; with real keys, none yet.
- **Cloudflare returned 403 to `Python-urllib`**: the VPS model and the pairing would not have worked from OSYR. Every request now carries `User-Agent: OSYR/1.0` (`ai.headers()`). The test mock server rejects that agent like Cloudflare.
- Disk installer: in the next image, wiping the whole disk (it will be tested on the HP 15-ba, which has an old OSYR version).

## Decisions already taken

- Buildroot **2026.08.1**, glibc toolchain, **x86-64 baseline** CPU (runs on any 64-bit PC).
- Buildroot's own llama.cpp (**b8117**) with `GGML_BACKEND_DL` + `GGML_CPU_ALL_VARIANTS`; `post-build.sh` moves the variants to `/usr/lib/ggml`. Checked in the b8117 code: it already has the `qwen35` architecture and the `qwen3vl_merger` projector, no need to bump the version.
- Milestone 0 model: `unsloth/Qwen3.5-4B-GGUF`, **Q4_K_M quantisation (2.74 GB)** + vision projector (`mmproj`). It is kept in `models/` (outside git) and `post-build.sh` copies it to `/usr/share/osyr/models/`. 7 GB ext4 root so that it fits. Since v0.58.0 the image ships the model that `etc/osyr/llama.conf` names (the fine-tuned `Qwen3.5-4B-osyr-p5-Q4_K_M.gguf`), and `post-build.sh` copies that one; `make model` still downloads only the base.
- Graphical session: sway (reads i3 configuration) + foot; wlroots with a software renderer if there is no 3D GPU. libseat uses logind (systemd), no seatd daemon.
- 16K local context; port 8083 as in the previous system.
- **mesa with LLVM** (29 Oct): iris and crocus (Intel), radeonsi (AMD) and llvmpipe require it in mesa 26; iris also needs the precompiled compiler (host-mesa3d + libclc). Buildroot silently drops iris if LLVM is missing. Before (28 Oct) it went without LLVM and on Intel and modern AMD sway drew with pixman.
- **Each image for real hardware bundles all the verified changes**: the build → download → write USB → test cycle is long. Verify on the VPS everything possible beforehand (Kconfig, build, QEMU, scripts run inside the image).

## First install on the HP 15-ba (4 Nov, v0.30.0)

- Diag `20261104-205124`: AMD A8-7410, 6.7 GiB, UEFI, `/home` on its own partition (not encrypted), battery absent (`BAT1`). Self-test 11/11, no failed units; sway starts and wifi connects (both pending on this machine).
- Slow CPU: local model 1.2 tok/s generating, 3.1 tok/s reading the prompt (first reply 189 s, the next 15 s); dictation 32 s for 1.3 s of speech. A remote provider makes sense here.
- **Bug** (reported by the user): `/pair` right after opening the chat, then "hello": the answer came only after the local model finished loading. The chat waited for the local warm-up (fixed prompt, minutes on this CPU) even with a remote provider. Fix: `wait_warm` only waits when the active provider is local. Native test `chat-switch-during-warmup` (`tests/slow_llama.py`, 60 s warm-up): fails before, passes after.
- **Emoji shown as boxes** (reported by the user): the image only had DejaVu (Sans Mono has no emoji). New package `noto-emoji` (Noto Color Emoji, CBDT, 10.7 MB, OFL; FreeType already links libpng) and `/etc/fonts/local.conf`, which puts it right after DejaVu and the generic families, before DejaVu Sans's black-and-white emoji. Checked with the target's fontconfig on the host; vm-check `emoji-font`. Pending: see it with the next image (terminal, bar, notifications, browser).
- Second diag (`20261104-214546`, voice tests): with Ollama Cloud (`deepseek-v4.1-flash`) the chat switched after `/pair` and answers in 0.5-2.5 s; `/look` works (4-12 s; once `LOOK_MODEL_FAILED`, all thinking, and it worked when asked again); one `RemoteDisconnected` from ollama.com. Self-test voice again 33.4 s for 1.3 s. No timings for Piper or dictation in the logs (not recorded).
- **Bug: `osyr-update-check.service` failed on the fresh install** (226/NAMESPACE): `ReadWritePaths=/var/lib/osyr /run/osyr-update`, and neither exists until something creates them. In the VM it passed because earlier checks had created them. Fix: `StateDirectory=osyr`, `RuntimeDirectory=osyr-update` (+ `Preserve`). vm-check `update-check-service` now runs it without both directories.
- **Diag asks before including conversations** (the user's request): `SEND_CHATS=ask` by default; with a terminal it lists the last ones (date and first question) and asks, default no; without a terminal, no. `--chats`/`--no-chats` and `SEND_CHATS=yes|no` do not ask. Help, chat prompt, `/report` and website updated. vm-checks `diag-no-chats-by-default` and `diag-chats`.
- **v0.30.1 asked for a restart** (the user: is it needed?): no. `live.plan` did not know `etc/fonts/` and, as with any unknown file, asked for one. fontconfig is read when each program starts: `etc/fonts/` is now per-use. Native test `live-update-no-reboot` with the files of v0.30.1.
- **Choosing the voice and the listening speed** (the user: "if it can only be done by hand, make it possible"): `osyr audio voice [status]`, `speaker <n>` (says a sample; the number of speakers is read from the model's metadata: es 2, en 904, the rest 1) and `listen fast|accurate` (`listen` was removed in v0.63.0: one listening model now). Saved per user in `~/.config/osyr/voice.json`; `osyr-say-piper` takes the speaker as a 3rd argument (otherwise the image's `sid`). `fast` downloads whisper `ggml-base-q5_1.bin` (60 MB, sha256 checked) to `~/.local/share/osyr/models/whisper`. Measured on the VPS with the espeak test sentence: base 4.0 s vs small 7.7 s, but clearly worse ("Madrid" -> "mafín"): an option, not the default. The agent knows the commands (status without asking); help updated. vm-checks `voice-speakers`, `voice-speaker-set`, `voice-speaker-range`, `voice-listen-accurate`. Pending: try `listen fast` with a real voice on the HP 15-ba.
- **Review of the voice commit** (11 Nov 2026, `/code-review xhigh`, 13 findings, all applied): the fast model is downloaded with `curl -C - --retry 5` (resumable, like the update) and checked with `image.file_sha256`; the chat gives `audio voice listen` 30 min and survives a timeout (before, the 180 s limit killed the chat with a traceback); the free-space message says the real figure and each error has its own hint. Prefs are re-read after the download (a speaker chosen meanwhile was lost) and a damaged `voice.json` (`"speaker": null`) falls back to the image's `sid` instead of breaking every spoken answer. The chat passes `--lang <spoken language>` to `audio voice speaker|status` and `--quiet` when the answer will be read aloud (the answer was cutting the sample off); bare `audio voice` is read-only. One `voice.lang_code()` for audio, speak and remind; `speakers()` cached (it read 256 KiB of the model on every answer). post-build now installs the voice's `voice` file, so status names it. vm-checks `voice-name`, `voice-prefs-damaged`, `voice-prefs-repaired`.

## Proposed improvements (reviewed 4 Nov)

Done: firewall (`nftables`), dictation into any window (`wtype`), reminders, clipboard tool, temperature in the bar and self-test, battery profile, update timer, file and help tools, browser (WPE + cog), disk installer with encrypted `/home` and own A/B (no RAUC), prompt cache kept across messages.

Still open:

1. Camera for vision (`/look camera`).
2. Image and PDF viewer, file manager.
3. Hands-free wake word ("Hey OSYR"), optional: CPU cost to be measured.
4. Model speed: speculative decoding with a small draft model. Measure on the HP.

## Shell tool and permissions (13 Nov, in v0.32.0)

First piece of stage 0 of [TRAINING-PLAN.md](TRAINING-PLAN.md); design and decisions in [SHELL-DESIGN.md](SHELL-DESIGN.md).

- `shell(command)` tool in `osyr-chat`: every command is classified first by `osyr/shellguard.py` (pass, confirm, block) and run by `osyr/shell.py` (bash as the user, no keyboard, 60 s, English output, trimmed to the model and saved whole).
- Questions now have three answers, for `osyr` commands too: yes, always (saved in `~/.config/osyr/permissions.json`, listed and removed with `/permissions`) and no (or typing what to do instead).
- `write(path, content)` and `edit(path, old, new)` tools (`osyr/edits.py`): the question shows the lines that change, the previous version is kept and `osyr files undo` puts it back. **Off by default** (`OSYR_WRITE=1`): with them the untrained 4B invents files instead of reading them.
- `osyr files find` understands phrases and `osyr files read` takes a bare file name.
- Tests: `tests/shellguard_cases.py` (table of commands and permission rules), `tests/edits_cases.py` and four agent tests in the native phase.
- The question for a heavy command carries a line computed by the system (`shellguard.effect()`): "This deletes 214 files (1.2 GB) in ~/Downloads", "This stops the wifi: the wireless connection drops".
- A turn has up to 12 answers of the model (`MAX_STEPS`, it was 6: short for a diagnosis). A call that comes back with the same result as before in the same turn is not answered again: the model is told to stop repeating, and the second time the turn ends with a notice. Tested with a scripted model (`tests/turn_cases.py`); not measured with the real model yet.
- Tested inside the image (13 Nov, image `309c1d2`, vm 153/154 and native 31/31): the chat's shell function in a real terminal with `sudo` — right password, wrong password three times, a "no", a program that reads the keyboard, the heavy-command line, a blocked command and the audit file. The one failure was the check itself (it took the notice "your password may be asked" for sudo's prompt), fixed afterwards and not run again yet.
- **The fixed prompt is about 2,000 tokens** with the shell, 2,380 with the write tools too (it was about 1,640 at v0.31.1, already over the 1,500 of the architecture). Decided 13 Nov: the limit is 2,000 until the model is fine-tuned, and 1,500 after.

## Containers for installing software (13 Nov, in v0.32.0)

Decisions in the table of [TRAINING-PLAN.md](TRAINING-PLAN.md): software is installed in a container (`osyr box`), one default box per user with Debian stable, empty at first, which sees that user's home folder. The official extensions (`osyr ext`) are set aside.

- **Engine in the image:** `podman` without root, with `crun` and `pasta` for the network (Buildroot packages; the kernel needed nothing new). It brings the `shadow` package: `login`, `passwd`, `chpasswd` and `useradd` are now shadow's (`su` is still BusyBox's); `newuidmap` and `newgidmap` are setuid. The range of the `osyr` user is in `/etc/subuid` and `/etc/subgid`.
- **Tried by hand in QEMU** (incremental build, 13 Nov): login on the serial console and `sudo` work with shadow; `podman info` says rootless, overlay, cgroups v2 with systemd; `podman run debian:stable-slim` pulls the image (81 MB), runs Debian 13.7 and `apt-get update` downloads its lists through `pasta`. Two minutes without KVM.
- **Seen there:** booted from the USB image, `/home` is the root partition, with under 1 GB free: little room for programs until the system is installed to a disk.
- **`osyr box`** (`osyr/box.py`): `install` (creates the box the first time: downloads `debian:stable`, sets up the user's language), `remove`, `search`, `list`, `status`, `run <command>` (programs without a window), `update`, `reset` (asks with a token). The box is a container named `osyr-box` run with `--userns=keep-id`: inside, the user is the same user and sees their home folder, the session folder (screen, sound) and `/dev/dri`. Empty folders cover `.ssh`, `.gnupg`, `.config/osyr`, `.local/share/osyr`, `.local/state/osyr`, the keyrings and the box's own storage. What the user asked to install is kept in `~/.local/share/osyr/box/`.
- **`osyr app`** (`osyr/app.py`): `list`, `run <name> [file]`, `stop <name> [--force]`, for the system's applications (never the terminal) and the box's. An application opens on the first free workspace from the third on (the second is the browser's) and the screen goes there. Windows and processes of the box are told apart from the system's by process, so closing the box's terminal does not close the assistant's.
- In the chat: reading commands (`box status/list/search`, `app list`) do not ask; the rest do. Box commands may take up to an hour and show their progress. The fixed prompt gained two lines and lost about as much from the voice and installer lines (not measured on the server yet).
- Tests: `tests/box_cases.py` with a stand-in for podman (34 cases); with the real engine inside the image, in `tests/vm-checks.sh` (they need the Internet).
- **First run in the image (13 Nov, image `d25097b`, vm 153/167):** 13 of the 14 failures were the box's, with one cause: `crun: write: No space left on device` when starting the container. crun copies into a tmpfs what was under it (`tmpcopyup`, the default), so the 64k folders that cover `.ssh`, podman's storage and the rest received the very content they hide. Fixed with `notmpcopyup` (`67d1148`). The other failure, `update-no-reboot`, came from testing an image older than the repository (a later commit touched the library, so the test update restarted `osyr-diskwatch`): not a fault in the code.
- **v0.32.0 published (13 Nov)** on `9ebee2b`: img, signed manifest, update image and ova; boots in QEMU in BIOS and UEFI. Decided by the user: published without repeating the checks in the VM; they test it themselves. **So the box has not yet worked with the real engine in any test**: `box-*` and `app-*` in `vm-checks.sh` are pending, and so is the user's result.
- Known limits (X11 programs: see "Xwayland" below, 4 Dec): programs that only speak X11 had no screen (no Xwayland in the image): `osyr app run` recognises their error and answers `APP_NEEDS_X11`, with a hint for the assistant to say so and offer another program; an application started by a script under another process name is found by its window's name only; USB disks mounted after the box started are not seen in it.
- Pending: the full `make test` with shadow in place (first-boot password, screen lock) and a build from scratch.

## Diag of 13 Nov on the HP 15s (v0.32.0) — in v0.33.0

A chat session with the local model on the HP 15s (i5-1035G1, 16 GB), sent with `/report` to look at the session and the CPU.

| Seen | Cause | Change |
|---|---|---|
| Asked which model it is, the agent could only say "local" | `osyr ai status` and `ai list` gave the name used in requests (`local`), not the model loaded | For the local provider both give the model the server has loaded (`Qwen3.5-4B-Q4_K_M`, from `/v1/models`); `local` only if it does not answer |
| The agent told the user to type `ai list`; in a terminal that does not exist | It quoted the commands as it writes them in its own tool, without `osyr` | A line in the fixed prompt: commands told to the user carry `osyr` in front |
| One turn took 6.5 min: `look` twice with the same question (144 s and 110 s), and a wrong answer | The repeat check compares results, and the vision answer differs every time | One `look` per turn; the second comes back `REPEATED` and counts towards ending the turn |
| 9 Dec 2026, the 35B: asked to add a local newspaper not in the catalogue, it guessed some eight feed addresses of its site in the browser (all "page not found") and called `news.add` again and again with the same `SITE_ERROR` until the step limit; then retold its failures almost word for word, and ended nearly every message with "¿Algo más?" | The repeat check catches only the same call twice; nothing in the prompt about retelling or closing questions | The agent core counts, in a turn, the failures of calls whose arguments the model made up (never what the person typed): 3 with one code in an application, 5 of one capability whatever the code, or 4 pages in a row of one site (grouped by its registrable name) with an HTTP status of 400 or more, a not-found title or a title already seen. Then the result tells the model to stop and ask the person, and that capability or site is refused (`GIVE_UP`, a repeat, except in the step that brought the words). A turn stopped on repeats ends with one more request whose calls are not run (`tool_choice` none), or a fixed line in the person's language, so the person is always told. The browser's extension now gives the page's HTTP status where WebKit has it. No prompt tokens; `give_up` and `last_word` in chat.log. The prompt's "Answer briefly" sentence now also says not to repeat what was already told nor end with questions like "anything else?" (+20 tokens). Families `giveup-guess-urls`, `giveup-same-error`, `no-restate`, `no-closing-question` (es+en) |
| "Throttled 9135 times" in 20 min | `thermal.throttle_count()` added each core's counter once per thread | A core counts once (by `core_id`) |
| Generation fell from 5.2 to 3.7 tok/s during the session, and the diag could not say whether from heat | Temperature was only measured at the end (72–79 °C, already cooling) | Each `reply` and `look` line of `chat.log` carries `temp_c`, `freq_percent` and `throttles` |

- Not changed: the agent called `look` with no question about the screen, answered "run it now" by repeating `ai list`, and translated "pair" badly. These go to the benchmark tasks, not to the code.
- Also seen, not touched: the clock starts one hour ahead until NTP corrects it (the RTC is probably in local time); the kernel reports old microcode (`0xbc`); an HP key without a keycode (`e02b`) fills the log; the sound self-test did not hear the speaker.
- Speed on this laptop, cold (`bench.txt`): 25.9 tok/s reading, 5.35 tok/s generating, with `-t 4 -tb 7`. The next diag will say, from `chat.log`, whether the drop is thermal or the firmware's power limit.
- Tests: `tests/turn_cases.py` (one look per turn, the count per core, the heat in the log); `ai-status-local-model` in `tests/vm-checks.sh`. Not yet built into an image or tried in QEMU.

## Diag of 13 Nov in VirtualBox (v0.32.0, the VPS's 35B as provider) — in v0.33.0

- **The voice got stuck repeating "hola" every second.** In the diag, two minutes after the last answer, `pw-play` was still playing the second sentence (`1.wav`) and the card was `running`. Read as: the emulated card (HDA, STAC9221) stopped taking samples and kept repeating its buffer (32 periods of 1024 at 48 kHz, 0.7 s), with `pw-play` waiting for ever. **Why the card stopped is not known** (not reproduced: there is no VirtualBox on the VPS); WirePlumber's settings for virtual machines were applied (`cpu.vm.name = oracle`, headroom 8192).
- **Change:** `osyr-say-piper` gives each sentence its length plus 10 s (`timeout`); past that it cuts it and reads no more, so the card goes idle and is suspended. Tried with stand-ins for the voice and the player: a normal reading is unchanged, a stuck one ends in 11 s and leaves no files. Not tried in VirtualBox. The espeak path (languages without a Piper voice) has no limit yet.
- The same self-test said "the microphone recorded nothing": sound in VirtualBox is to be looked at as a whole when the user can test.
- **The 35B as a provider worked** (`/pair`, "Other", `X-API-Key`, context 32768 typed by hand): 73 s for the first answer (the fixed prompt, read once), then 5 to 20 s; about 15 tok/s generating. It also listed the commands without `osyr`, and the user typed them back into the chat: the prompt line of the previous section covers it.
- Seen, not touched: `/pair` answers "Check the API key" when the address does not resolve (a typo in the host name); the self-test waits 25 s for BlueZ where there is no adapter.

## Still pending (4 Nov)

- **Hardware tests with v0.30.0** (`osyr-hwtest` covers most of them): on the HP 15s, beep and microphone, speed between messages, wifi from the agent, screen lock, `/pair`; on the HP 15-ba, sway start and wifi at first boot; on the 2014 one, `/update` from v0.26 (code, then image).
- **Browser in the image**: `wpe:browserOptions`, cog's `app_id`, cookies in automation mode, llvmpipe in QEMU.
- **A smaller system update (asked by the owner, 30 Nov).** `osyr update image` always downloads the whole system, 0.4 GB, even when a version changes a few lines: it writes the other half of the disk whole, which is what lets a version that does not boot go back by itself. Decided the same day: **it goes into the next version (v0.35.0)**. An update downloads only what changed between the version installed and the new one, and the way back stays. The idea: the laptop copies the system it runs into the other half, compares it piece by piece with the new version and downloads the pieces that differ. Measured on 30 Nov between v0.33.0 and v0.34.0: block by block it saves nothing (26 % of the blocks differ, 690 MB compressed against the 417 MB of the whole download: a rebuilt filesystem puts the same files elsewhere); file by file, 13 files of 17,600 differ, 0.1 MB. So the update has to compare files, not blocks. The kernel is inside that filesystem on an installed disk (`/boot/bzImage`); the ESP only has GRUB, `grub.cfg` and `grubenv`, so an update changes nothing else. `osyr update code` already brings scripts and configuration alone, in seconds, but a version published with an image always takes the image's path.
  - **Proved on the 2014 laptop, 1 Dec (v0.35.0 to v0.35.1, published with `OSYR_FILE_UPDATE=1`):** `/update` took about five minutes from the first request to the restart (20:19 to 20:24), and the machine came back on slot B with the new code. From the server's log it downloaded the signed manifest, the list of files (0.7 MB) and five objects (26 KB): about 0.75 MB of data against 418 MB before. The manifest and the list were fetched three times each (check, estimate, apply), 2.2 MB in all: room for a cache of the list between the steps.
  - **Designed and written on 30 Nov; in the image of `9d4fd34` and proved in a VM on 1 Dec; not switched on for publishing** (branch `accounts-double`; design in `ARCHITECTURE.md`, "File-by-file image update"). `scripts/image-files.py` makes the signed list of every file of the root and one compressed object per content, and publishes and prunes them; `image-manifest.py --files` adds `FILES`, `FILES_SHA256`, `FILES_SIZE` and `OBJECTS` to the manifest; `publish.sh` does both only with `OSYR_FILE_UPDATE=1`. `image.py` builds the free slot from the running system's files plus the objects that differ, checks every entry against the list after mounting it again, and on any failure goes on with the whole image as before. `FILE_UPDATE=no` in `update.conf` turns it off on a machine.
  - **Proved without a VM**: `tests/image_cases.py` (75 cases: the list, tampering with list and objects, each kind of difference refused by the last check, the limits, publishing and pruning). With the real images: the list and objects of v0.34.0 made from `osyr.img` (the files without an object are exactly the manifest's `MODELS`, same sha256); then, with v0.33.0's root mounted read-only as the running system, `files_update` made a new ext4 in a file, took 15,190 files from v0.33.0 and 11 objects (24,428 bytes, plus the 714,956 of the list, against 417,646,828 of `osyr-update.img.xz`) and passed its own check; `find` and `sha256sum` over the result and over the real v0.34.0 root give the same 19,878 entries (type, mode, owner, time, size, links, target) and the same 15,867 hashes. 29 s on the server, with the models as holes: on a laptop the 3.6 GB of models are copied and read again, so minutes.
  - **Proved in a VM on 1 Dec** (`make test-install`, the part `update-image`, with the image of `9d4fd34`, whose `image.py` is the tree's; QEMU without KVM; ten new checks `update-image-files-*`; two runs: 23 of 24, the one failing being the new test's own `ls` of `/boot` without sudo, then 24 of 24). The test publishes the image under test file by file to its own web server: the root of `osyr.img` mounted read-only with an overlay on top that adds one file and lengthens another (`/usr/share/osyr/file-update-test`, `/usr/lib/os-release`), `scripts/image-files.py build` over it as `publish.sh` runs it (19,879 entries, 14,608 objects, 518 MB, 1 min 40 s), and `image-manifest.py --files`. Mounting needs sudo: without it those checks are skipped with a message and the rest runs as before. On the installed disk, after the whole-image update, its boot and the rollback that were already tested (manifest without `FILES`: unchanged, they pass):
    - `check` says "about N MB to download" instead of "0.4 GB to download"; the check asks for less than 20 MB and does not keep the number (the list is 0.7 MB of it) (`update-image-files-check`).
    - `apply` from A builds B with the laptop's own `mkfs.ext4`, takes 15,192 files from the running system and downloads 10 (the two changed ones and what the installation and the test had edited in A: 0.0 MB), passes the check after mounting again and ends with RC=0, without "Downloading OSYR", "Writing the new system" or "Copying" (`update-image-files-apply`). The web server's log shows the list, ten objects (as many as it says, the two changed ones among them) and no request for `osyr.img.xz` or `osyr-update.img.xz` (`update-image-files-download`). So `curl --parallel` with its configuration file and `xz` work as the image has them.
    - GRUB boots the slot made this way; the two changed files are there; wifi, password, `CTX` and `/home` are kept; `osyr-boot-ok` confirms it: `slot=b`, `try=` empty (`update-image-files-boots-b`, `-changed`, `-kept-state`, `-confirmed`).
    - **A damaged object**: the last update of the test now starts from that B and its manifest has the list and no small image; the object of `etc/osyr/update.conf` (which the machine needs, because the test edits that file) is replaced on the server by the xz of another content of the same size. The same `apply` says "Updating file by file was not possible (the downloaded etc/osyr/update.conf is not the file in the signed list): downloading the whole system", downloads the 4.3 GB image, writes it over A and ends with RC=0; A then has the whole image's root (neither of the two changed files) and its kernel (`update-image-full`, `update-image-files-damaged`). With its kernel removed, GRUB tries A once and goes back to B, the slot made file by file, which boots a second time (`update-image-fallback`, now in the direction B to A).
    - Time in the VM (no KVM): the file-by-file `apply` 7 min 30 s and 10 min 25 s in the two runs, against 7 min 50 s and 8 min 15 s of the one with `osyr-update.img.xz`: no faster, because copying and reading again 7 GB is what takes the time, not the download. The part `update-image` alone goes from 35 to 50-54 minutes (one more boot, one more `apply`, and the attempt before the last whole-image one).
  - **Not proved**: a real laptop (time, and a system changed by weeks of use and by `osyr update code`); a real pair of versions on an installed disk (the two versions of the test are one image with two files changed; v0.33.0 to v0.34.0 was done only on the server, see above); `rollback` from a slot made file by file (the code is the same for both kinds of slot, and the fallback above boots one twice); a missing object, a damaged list, a model of another size and the limits (2,000 files, half the download) in a VM: `tests/image_cases.py` covers them without one; an encrypted `/home` (the update test uses the plain install); Cloudflare in front of thousands of small objects. `publish.sh` with `OSYR_FILE_UPDATE=1` was still not run whole (the test runs `image-files.py build` and `image-manifest.py --files`, not `image-files.py publish` nor the script). **For the owner to decide**: whether v0.35.0 is published with `OSYR_FILE_UPDATE=1` (0.5 GB more in `releases/`; machines with v0.34.0 or earlier ignore the new lines and update as before: `/update` takes the image's path with the `image.py` they have, so the first update that goes file by file is the one after v0.35.0).

## Lessons from this milestone

- Changing `configs/osyr_x86_64_defconfig` was not enough: `make` did not reapply it and the new package (sherpa-onnx) did not reach the image. Fixed in the `Makefile`; even so, after touching the defconfig, check `.config`.

- Enabling a package that gives new options to others already built (ICU → HarfBuzz) does not rebuild them: WPE failed to configure without `libharfbuzz-icu` (31 Oct). After enabling large packages, look at which already built packages have `ifeq ($(BR2_PACKAGE_X),y)` for the new ones and run `<package>-dirclean` on those that need it.

- Kconfig silently drops options whose dependencies are missing (it happened with `MESA3D_GALLIUM_DRIVER_IRIS` without LLVM). After touching the defconfig, check that every `BR2_...=y` is still in `build/output/.config`.
- With `BR2_PER_PACKAGE_DIRECTORIES`, changing the configuration of a base package (systemd, PAM) requires a build from scratch (`make clean all`); with ccache it is ~30 min.
- In Buildroot 2026.08's `users.txt`, uid `-1` = system and `-2` = normal user. Better to pin it.
- **wlroots does accept llvmpipe** in virtual machines: with `virtio_gpu` without virgl, mesa falls back to `kms_swrast` on the hardware device, wlroots does not detect it as software and sway draws with 4 llvmpipe threads. That is why mesa is asked for the driver before starting sway, instead of trusting wlroots. Check the real renderer through the threads (`/proc/$(pgrep -x sway)/task/*/comm`).
- The image userland is partly BusyBox (`tar` without `-z`): a script that works on the VPS can fail on OSYR. Test it inside the image (QEMU serial console on a socket).
- QEMU on the VPS runs without KVM: the model speed there (~0.4 tok/s) says nothing; measure on real hardware.
- The disk filled up mid-build (3 Nov: kernel with debug info, 25 GB, plus the old tree). Now `make` runs `scripts/disk-guard.sh` first: it deletes build dirs of packages no longer in the configuration or with an old version (Buildroot never does), images and .ova of versions that are neither published nor current, all but the latest `build/prev-*` and the 3 latest `build/web-prev-*`, and stops if less than 30 GB are free (100 GB without `build/output`; `OSYR_MIN_FREE_GB`). `make prune` only frees. A full `build/output` is ~80 GB.

## Lessons learned (do not repeat)

- No initramfs: disk and USB controllers must be `=y` in the kernel or the root does not appear (black screen).
- GRUB on UEFI reads `/EFI/BOOT/grub.cfg`: Buildroot's points to the FAT partition and gives a black screen.
- Scripts edited on Windows: normalise CRLF and run `chmod +x` **afterwards**.
- Buildroot's generic `grub.cfg` in the root confuses GRUB's search: it is deleted.

## Build (on the VPS)

```bash
git clone https://github.com/ccarrillomanzanares/osyr && cd osyr
make model   # Qwen3.5-4B Q4_K_M + mmproj into models/ (~3.4 GB)
make         # clones Buildroot 2026.08.1 into build/buildroot the first time
make qemu    # or 'make qemu-uefi'; QEMU_DISPLAY=vnc=:1 on a headless server
```

The image ends up in `build/output/images/osyr.img`.

## Unattended test bench (14 Nov)

- To test on real hardware without the user at the keyboard: `scripts/bench-setup.sh USER@SERVER`, run once on the bench machine as the normal user (`--remove` undoes it). It is not in the image: a tunnel key, an SSH server on `127.0.0.1:2022` that accepts one key, and the reverse tunnel to the server's `127.0.0.1:2222`, as two user services in the home folder (they survive image updates; no root). The machine's public key travels in an `osyr-diag` description; the server's entry for it only allows that one listening port and answers with the key allowed to log in.
- The bench is the 2014 laptop (no AVX2) with a remote provider: it covers hardware, the system, updates, the box and the agent's tools and confirmations. The local model's speed and heat are still measured on the HP 15s.
- Tried on the VPS with a stand-in laptop (stubbed `systemctl` and `osyr-diag`): key exchange, login, terminal and file copy through the tunnel; the bench's key gets no shell and no local forward on the server. The configuration parses with the image's `sshd` (10.6). Not yet run on the laptop.
- **First find of the bench (14 Nov): machines installed before 12 Nov were never offered a new image.** The laptop ran the v0.30.0 image with the v0.32.0 code and `osyr update image check` said it was up to date. `image.is_newer()` asked git whether the running image's commit is an ancestor of the published one; since the history was started again on 12 Nov it never is (and in a fresh clone the old commit does not exist: the check failed instead). Now, when the two commits are not related or the old one is missing, the dates decide: the published commit must be later than the build date in `/etc/osyr/build-info`. An old signed manifest replayed to a newer machine is still refused. `tests/image_cases.py` (11 cases, in the native phase); with the fixed file copied to the bench, `check` offers v0.32.0 (0.4 GB). The fix reaches other machines with the next signed version, through `/update` (code), and then the image is offered.
- **`osyr-hwtest --auto` on the bench (14 Nov, v0.30.0 image with v0.32.0 code): 31 ok, 3 warnings, 0 failed, 9 skipped.** The 4B on the A8-7410 (no AVX2): 3.0 tok/s reading, 1.2 tok/s writing, 73 °C without throttling; whisper took 31.7 s for 1.3 s of speech. Looking at the screen through the remote provider works (Ollama Cloud, 3 s, right description): this closes the pending point of 1 Nov. Three fixes to the test, not yet in an image: `vision` no longer skips with a remote provider (one look and the question); `wl-copy` kept the test's output open, so a run without a terminal never ended; `update-check` without root is a skip, not a warning. Still seen: the test reminder's notification stays on screen; cookies are lost when the browser closes (known).
- **Full `make test` on `15a1f17` (14 Nov): 217/224**, the first complete run with the box and with shadow. Native 33/33; the box and the applications pass in the VM with the real engine (`box-*`, `app-*`), except `box-run`, where the check expected English and GNU hello answered in the VM's language (the check now takes both).
- **No password could be changed in v0.32.0** (the other six failures: `firstboot-password`, `firstboot-root-locked` and the four `update-image-*` that change the password first). shadow's `passwd`, `chpasswd`, `newusers`, `chfn` and `chsh` include a PAM stack called `system-auth` that the image did not have: `pam_chauthtok() failed: Permission denied`. So the first boot of v0.32.0 could not replace the default password. Reproduced on the bench laptop (v0.32.0) and fixed there by adding `/etc/pam.d/system-auth` (pam_unix, sha512): `chpasswd` then works. It is in the overlay, so it reaches installed machines with the next signed version through `/update`. Not yet run again in the VM.
- **The bench laptop froze twice on 14 Nov; the wifi driver, not the load.** The card is a Realtek RTL8723BE (`rtl8723be`). First time: the link to the router was lost at 09:39 and, at 09:55, a scan to reconnect left a CPU stuck while waking the radio from its idle power saving (`watchdog: BUG: soft lockup ... [iwd]`, in `rtl_ips_nic_on`, 21 times until the power button). Second time: the link was lost at 12:59 and the log ends at 13:01, with the machine found frozen; no lockup line reached the disk, so the same cause is likely, not proven. **Change:** `/etc/modprobe.d/rtl8723be.conf` with `ips=0 fwlps=0` (no power saving for this card). On the bench, with the setting loaded: 20 scans with the wifi disconnected, each seeing networks, reconnection, no lockup. That path froze once in 16 minutes of failed scans, so only days without a freeze will confirm it. Not yet built into an image.
- Seen with it: after `modprobe -r rtl8723be && modprobe rtl8723be`, iwd saw no network until it was restarted. With a cable plugged in, the system uses it by itself (route metric 100 against 600 for wifi) and the wifi stays connected. When the bench's connection dies, the server keeps the tunnel's port for a long time (no `ClientAliveInterval`; it took from 12:59 to 13:00 this time, and a manual kill in the morning): pending.

## Where the model runs: `osyr ai advise` (14 Nov) — in v0.33.0

- **Why:** the local 4B is not usable on either of the user's laptops, and nothing told them so: it just started. The person has to see the choices and what each costs on their own machine.
- **`osyr ai advise [--measure]`** (`osyr/advise.py`): reads memory, AVX2, cores and graphics cards; `--measure` asks the local model for one short answer and keeps its reading and writing speed (`~/.local/state/osyr/ai-speed.json`). From them, the wait for a simple request (two answers of the model: 350 tokens read, 100 written). Up to 15 s is fine, up to 30 s "slow, but usable", beyond that the local model is not recommended. Three choices, one marked as recommended: the model on this computer, a large model on this computer (never available yet: it says whether the machine has the memory), a model on another machine (`/pair`, or the provider already added). It changes nothing.
- **First start:** a last step, "ASSISTANT", measures, shows the choices and, when a server is recommended, offers `/pair` there. **Chat:** `/ai advise`. **Agent:** `ai advise` is in its list, as a read-only command.
- **Checked against what was measured:** HP 15s (25.9 and 5.35 tok/s) gives 32 s and recommends a server; the VPS (27.9 and 7.5) gives 26 s, and the median task of the candidates there was 29 s. **Run on the bench laptop** (A8-7410, the code copied to the home folder): 80 s to measure, 3.2 and 1.2 tok/s, 193 s for a simple request, a server recommended.
- Tests: `tests/advise_cases.py` (29 cases, native phase); `ai-advise` in `tests/vm-checks.sh`. The first-start step and the VM check have not run in an image yet.

## A large model on this computer: `osyr ai local` (14 Nov) — in v0.33.0

- **What:** `osyr ai local list | get <id> | use <small|id> | remove <id>` (`osyr/models.py`); in the chat, `/model`. One model can be downloaded today, `large`: the base Qwen3.6-35B-A3B in Q4_K_M with its vision projector, 23 GB, from Hugging Face (`unsloth/Qwen3.6-35B-A3B-GGUF`, Apache-2.0, the address pinned to one revision). The user's decision: the base model now, replaced by the one fine-tuned for OSYR, served from ccmai.org, when it exists.
- **Where it lives:** `/home/.osyr/models`. The system partition is 8 to 16 GiB and the model does not fit; in `/home` it also survives image updates. `llama.conf` names it with its full path (`use` writes `MODEL` and `MMPROJ` and restarts the service); if the file is gone, `osyr-llama` falls back to the image's model. The two model services keep `/home` hidden (`ProtectHome=tmpfs`) and see only that folder, read-only.
- **Download:** asks first (`download-large`, with the size and the licence), checks the free space, continues a cut download (`.part`, HTTP Range) and checks each file's sha256 before using it; a wrong file is deleted. `use` refuses below 30 GB of memory unless `--force`.
- **The menu** (`osyr ai advise`) now offers it when the machine has the memory, says what to type in the chat for each choice, and gives the measured wait to whichever local model is loaded.
- **Tried:** `tests/models_cases.py` (25 cases, native phase: a cut and resumed download, a wrong checksum, no space, the switch and back). Against the real site, from the VPS: a ranged request on the 22 GB file answers 206, and the projector (0.9 GB) was resumed after its first 10 MB and passed its checksum.
- **Not tried:** the 35B loaded by OSYR on a machine with 32 GB (the user has none; failures are to come in as GitHub issues), nor its speed there. The service reading a model from `/home` has a VM check (`model-from-home`, `model-service-home-hidden`) that has not run yet.

## The model on a graphics card: `osyr ai gpu` (14 Nov) — in v0.33.0

- **Build:** `BR2_PACKAGE_LLAMA_CPP_VULKAN` gives one more backend library (`libggml-vulkan.so`) next to the CPU ones, and Mesa gets its Vulkan drivers for AMD (radv) and Intel (anv). llama.cpp compiles its shaders with `glslc`, which Buildroot does not package: `package/shaderc` builds it for the host, with glslang, SPIRV-Tools and SPIRV-Headers at the revisions its `DEPS` names (`external.mk` adds the dependency). **NVIDIA cards are out:** there is no Vulkan driver for them here; the menu says so when it finds one.
- **Off unless asked:** llama-server offloads by itself to any card it finds (`-ngl auto` is its default), and an integrated card can be slower than the processor. `osyr-llama` passes `--device none` unless `llama.conf` has `GPU=on` (or a device name).
- **`osyr ai gpu status | on | off`** (in the chat, `/gpu`): `on` takes the processor's speed, switches, waits for the model and measures again. It keeps the card only if a simple request is faster (`--keep` to force it); if the model does not start or does not answer on the card, it goes back to the processor by itself and asks for a `/report`. `osyr ai advise` names the card and how to try it.
- **Services:** the two model services see the cards' render nodes and no other device (`DevicePolicy=closed`, `DeviceAllow=char-drm`, group `render`), and Mesa's shader cache goes to their cache folders (the vision one now has its own).
- **Tried:** host-shaderc and llama.cpp with Vulkan build; the new `llama-server --list-devices` runs on the VPS (no card there, an empty list). `tests/models_cases.py` covers the switch with a stand-in card: faster and kept, slower and reverted, not starting and reverted.
- **Not tried:** any real card. The format of the device list is taken from llama.cpp's source, not seen. The two laptops have integrated cards with Vulkan (Radeon R5, Intel UHD), where it can at least be seen to start; a discrete card is for whoever has one, through GitHub issues.

## Tests by piece, and the v0.33.0 image tested (17 Nov)

- **Why:** a whole `make test` takes about two hours without KVM (native 5 min, vm 83 min, install over 90) and two runs in a row were cut when the session ended, leaving no log.
- **`ONLY=`**: `make test-vm ONLY=models,firstboot` runs only those parts: the 27 named sections of `tests/vm-checks.sh` (`# --- [name]`) and `firstboot` in the vm phase; `install` and `update-image` in the install phase. `make test ONLY=...` runs the phases that have one of them. A section must not need an earlier one. The vm phase with two parts took 10 minutes. `update-image` alone took 90 (36 of them in `update-image-full`, 21 in `update-image-apply`): still to be cut into pieces.
- **Log:** every run writes `build/test-results/run-DATE-PHASE.log` as it goes, with the time on each line and, for the vm phase, the minutes each section took.
- **The image of `c8186f9` (v0.33.0), in three runs:** 16 Nov, whole run cut in the image update: vm 170 of 171 (the native count was not kept: no log then). 17 Nov, `ONLY=models,firstboot,update-image`: the three model checks, `firstboot-password` and the 13 `update-image-*` pass. 17 Nov, `ONLY=firstboot`: 4/4. So passwords can be changed in the image, and the image update works with them.
- **Two failures were the tests' own:** `model-from-home` copied the 4B into `/home`, which does not fit in the USB image (now a hard link, a copy only where `/home` is another partition); `firstboot-root-locked` typed its command while the new last step of the first start was still measuring the model (the test now waits for it: `firstboot-assistant`, new).
- **The rest, the same day:** `make test-install ONLY=install` 15/15 (encrypted and plain installs, their boots in BIOS and UEFI). `make test-native` 33/35, then 35/35 when repeated: in the first run the 4B wrote `cd /work && mkdir alpha` where it was asked for `cd work`, the guard blocked it (rightly: `/work` is the system's) and `shell-permission-saved` fell with it. The model's slip, not the image's; the same binaries passed on 14 Nov and in the repeat. One more task for the benchmark: a relative path turned into an absolute one.

## Simulated hardware and the disposable session (23 Nov)

**8 Dec 2026: the web sandbox was removed** (the owner's decision, no copy kept). Gone from the repository: the service
(`sandbox/server.py`), its installer (`sandbox/install.sh`, `scripts/publish.sh sandbox`), its log summary
(`sandbox/report.py`), the fixed-prompt helper (`sandbox/prefix.py`), the page (`web/try/`) and the service's cases in
`tests/sandbox_cases.py`. Gone from the VPS: the `osyr-sandbox` unit, `/opt/osyr-sandbox`, `/etc/osyr-sandbox` (with
its copy of the 35B's key), its logs, its sudo rule, modprobe and slice files, the `osyr-try` and `osyr-sandbox`
accounts, and `/osyr/try` in the web server. What stays, because the benchmark uses it: the session
(`sandbox/session`, `inside.sh`, `skel`, `bin`), the model gate (`modelgate.py`), the relay, the system-call filter
(`seccomp.py`) and the doubles; `OSYR_SANDBOX=1` still marks a session for the chat. The notes below are the history.

Two pieces of the plan built ahead of their stage because the web sandbox (`ccmai.org/osyr/try/`, decided on 23 Nov) needs both: the hardware doubles of stage 0 and the disposable container of stage 3. The benchmark will use the same two.

- **Doubles** (`tests/doubles/hw.py`): one program under the names `busctl` (iwd, BlueZ and logind's brightness), `iwctl`, `ip`, `wpctl`, `pw-dump`, `pw-play`, `swaymsg` and `wl-mirror`, put first in the `PATH`. They answer what `osyr net`, `audio`, `ui` and `bt` ask, in the real programs' format, so the real `osyr` code runs unchanged. The pretend machine is one JSON file (`OSYR_DOUBLES_STATE`), created from a scenario (`tests/doubles/laptop.json`: five wifi networks with passwords, a wired card with no cable, four Bluetooth devices of which one refuses to pair, two displays, a sound card, and a `/sys` with backlight, battery and temperature). Deleting the file resets the machine. Scans take a moment and unknown Bluetooth devices show up only after a scan.
- **One switch added to the image code:** `OSYR_INTERNET` (1 or 0) answers the Internet check of `osyr net status`, like the other `OSYR_*` test switches.
- **Session** (`sandbox/session DIR [command]`): the image root (`build/output/target`, read-only, with this repository's `osyr` code over it) as a `bwrap` container: no network, its own process list, the pretend `/sys`, a 256 MB home folder in memory with sample documents (`sandbox/skel`), and no way to become root. Memory (1 GB), processes (256), CPU (two cores) and time (15 min) are capped with `systemd-run --user` and `timeout`. Without a command it starts `osyr-chat`. Everything is gone when it ends.
- **Model gate** (`sandbox/modelgate.py`): the session's only way out is one Unix socket; `sandbox/relay.py` gives the chat a local port for it. The gate answers only `GET /v1/models` and `POST /v1/chat/completions`, rebuilds each request from the fields the chat uses (text messages, tools, `max_tokens` capped), puts the model name and the key in itself, caps requests per session and lets one request at a time through to the server. The server's address and key never enter the container, and its error texts are not passed on.
- **Tried:** `tests/sandbox_cases.py` (native phase, 32 checks): the `osyr` commands against the doubles inside a session, isolation (no network, read-only system, no `sudo`, the upload token hidden, home capped, a new session starts clean) and the gate against the fake provider. By hand: the memory, process and CPU caps, and a whole conversation of `osyr-chat` inside a session through the gate, with the image's `llama-server` and the 4B on the VPS (wifi scan, a volume change with its question).
- **Known limits:** the system files look owned by `osyr` inside (the root folder belongs to the build user; the write protection is the read-only mount). `/proc` shows the VPS's processor count, memory and mount paths. The chat treats the gate as a remote provider, so what `remember` saves is not sent back to the model. `look`, voice, graphical programs, `osyr box` and `sudo` do not work inside. The session runs as the build user: before it is opened to anyone it has to run as a user of its own.
- **Service** (`sandbox/server.py CONFIG`, standard library only): listens on 127.0.0.1 for the web server in front and carries a terminal over a WebSocket (text frames are JSON, binary frames are screen output). Per visitor: access code while the sandbox is private, only the sandbox's own page as origin, one session per address and a number per hour, a queue with the position told as it moves, then the session on a pseudo-terminal with its own gate. It ends the session on time (15 min), after 5 min with nobody typing, when the page closes or when the switch file appears, and deletes its folder. The log has one line per session (length, why it ended, requests and tokens); no conversation is written down. The settings and their defaults are at the top of the file; the work folder needs a short path (a socket lives in it).
- **Page** (`web/try/`): the notice of what the sandbox is and is not, the access code when one is set, and the terminal (xterm.js 5.5.0 and its fit add-on, MIT, copied into `web/try/vendor`) with the site's look and the time left.
- **The gate passes on a 400 of the server** (the request is too long, or a field is not taken): the chat reads it to trim the conversation or to go on without tools. Every other error text stays outside.
- **Tried (23 Nov):** `tests/sandbox_cases.py` now has 45 checks; the service ones run a session whose chat reaches the fake provider, the queue, the limit per address, the switch and the clean-up. By hand, in a headless Chromium on the VPS against the service with the image's `llama-server` and the 4B: the page, a session, a question answered with `osyr net wifi scan`, `/exit`.
- **Installed as a private test (23 Nov, night):** `scripts/publish.sh sandbox` (`sandbox/install.sh`) puts the image root (without the models, with the repository's `osyr` code over it) and the sandbox code in `/opt/osyr-sandbox`, owned by root; the settings in `/etc/osyr-sandbox/config.json` (created once, with a random access code); a systemd unit; a sudo rule; and the page in `ccmai.org/osyr/try/`. Two users that cannot log in: `osyr-try` runs the service and holds the model server's key, `osyr-sandbox` runs the sessions and can read neither the key nor any home folder. The site's settings got two `ProxyPass` lines (WebSocket and status); the page is linked from nowhere.
- **The session, hardened for it:** it takes its settings as options (the service starts it through sudo, which drops the environment), writes nothing outside itself (`/sys` in memory, the two user files through descriptors), is always uid 1000 inside, cannot make user namespaces, and runs under a system-call filter written by `sandbox/seccomp.py`: no new namespaces, mounts, tracing, kernel keys, BPF, performance counters or io_uring, and only Unix and Internet sockets. `sudo` inside answers with a plain sentence.
- **The service, behind Cloudflare:** the visitor's address is the last one of `X-Forwarded-For`, which the web server in front writes itself (`trusted_proxies` is empty since 5 Dec 2026: listing the CDN's networks there let a visitor inside one of them be counted as an address of their own choice), and an IPv6 /64 counts as one visitor; it sends a ping every 25 s (a proxy closes a connection that says nothing); open connections are capped, in all and per address; waiting for an answer no longer counts as being idle. **Found by trying to break it:** a visitor who stopped in the middle of a message while queueing held the queue's lock, and with it every other visitor; reading a visitor's socket now happens outside the lock and gives up after 30 s.
- **The model is the VPS's 35B** (the user's decision, with the existing key of that server, copied to `/etc/osyr-sandbox/key`; nothing of that server was changed). The gate reaches it on the loopback address under its own TLS name. Two things made it usable: the gate adds `enable_thinking: false` to every request (it dropped the chat's own field, and the 35B was spending most of each answer on reasoning), and the service has the server read the chat's fixed prompt ahead of the visitors and again every 20 minutes (`prefix_file`, written at install time by `sandbox/prefix.py`; never taken from a request).
- **Measured through `https://ccmai.org/osyr/try/` (23 Nov), the 35B on the VPS's processor (14 threads):** it reads at 15 to 36 tokens per second and writes at 3 to 8. The fixed prompt (2,160 tokens) takes 150 s to read, once; with it already read, a turn with one command takes 23 to 56 s with one visitor and 40 to 80 s with two at once. With reasoning on and the prompt unread, the first answer had taken 184 s and a turn about four minutes. The settings are two sessions at once and two requests at once; the third visitor waited in the queue and got in when one left.
- **Checked on the installed service:** a wrong code and a foreign origin are refused; the limits are those of the session's own scope (1 GB, 256 processes, two cores, no swap); closing the page leaves no process and no folder; `osyr-sandbox` cannot read the build user's home folder or the settings.
- **The chat inside** greets with what can be tried there instead of the commands that make no sense (`/install`, `/pair`, `/voice`), and ends with a plain sentence if the model does not answer (`OSYR_SANDBOX=1`).
- **Two gaps of the product found by the 35B in the sandbox, fixed:** no command told the agent the battery's charge (`osyr sys power` now gives it), and `files read shopping_list.txt` did not find `shopping-list.txt` (a bare name now matches with `-`, `_` and spaces taken as the same when nothing matches exactly).
- **Not done yet:** the user's own try of the private test; the button on the front page; the two decisions before opening it (whether anything of a conversation is kept: nothing is today; whether the sessions move to another machine). Known limits that stay: `/proc` shows the VPS's processor count and memory; the system files look owned by `nobody` inside; `remember` is not fed back to the model.

## Handing a task to the second model: `ask_server` (23 Nov) — in v0.33.0

The last of the "first priority" features of stage 0 of [TRAINING-PLAN.md](TRAINING-PLAN.md).

- **What:** a fifth tool of the chat, `ask_server(task)`, offered only to the local model and only when there is a second model: the provider chosen with `osyr ai second <name>`, or the only provider there is (`osyr ai second off` turns it off; `osyr ai second` shows it). With no provider the tool is not in the prompt, so machines without a server pay nothing for it.
- **It asks first,** as decided on 13 Nov, because the conversation leaves the computer: yes, always for that provider (a saved permission, listed and removed with `/permissions`), or no. A "no" goes back to the local model, which is told not to insist.
- **Then the second model goes on with the same turn:** it gets the conversation so far and the same tools (without `ask_server`), runs its commands under the same questions and protections, and answers. The next message is the local model's again. What the user asked to remember is not sent, as with any remote provider.
- If the server does not answer, the local model is told to do what it can and say so.
- **Tried:** eight cases with a scripted model in `tests/turn_cases.py` (no server, declined, accepted and going on there, back to the local model, "always" not asked again, what the second model is shown).
- **Tried with real models (24 Nov):** the 4B on the VPS handing a service that does not start to the VPS's 35B, in the benchmark's sessions, four conversations in which the user asks for the hand-over outright. The 4B called `ask_server` in the four. The first time the 35B then answered "the task has been handed over": it read the small model's call back as if someone else had the task. **Now it gets the conversation without that call, and a note in its system prompt saying the task is its own.** Tried again: in two of the four it read the service's log, corrected the file, restarted the service with `sudo` and confirmed it; in the other two it looked elsewhere (packages, the hardware test) and ran out of steps. Five minutes each on the VPS's processor.
- It costs 113 tokens of the fixed prompt when a second model exists (2,113 with the shell). Not built into an image.

## The benchmark's runner (23 Nov)

Built ahead of stage 1 on top of the disposable session and the doubles, following the draft of [BENCH-TASK-FORMAT.md](BENCH-TASK-FORMAT.md) (families with sampled variants); the format is still to be approved and the 30–50 families are not written.

- `bench/families.py` draws the variants of a family file (TOML): variant `n` is always the same conversation. `bench/driver.py` runs inside the session: it puts the variant's files and notes in place, photographs the machine (home folder, pretend hardware, `/sys`, memory), types the turns into the real `osyr-chat` on a terminal, answers its questions as the variant says, and photographs the machine again. `bench/verify.py` judges outside, with the format's fixed vocabulary and its defaults (no hand-over outside the `escalate` category, no more than 12 calls in a turn). `bench/report.py` gives every score with its 95 % interval, by resampling families and their variants, and compares two runs variant by variant.
- `make bench BENCH_MODEL=file.gguf` (`bench/run.py`): starts the image's `llama-server` with that model, gives each session the server itself on the chat's usual local port (`sandbox/relay.py --from-socket`), so the chat runs as on a laptop, at temperature 0 with one seed per run (`OSYR_TEMPERATURE`, `OSYR_SEED`, new in `osyr-chat`). One variant at a time; a cut run goes on where it stopped. Results in `build/bench/<label>/`.
- The session gained what this needs: `--env OSYR_NAME=VALUE`, `--share DIR`, an empty home folder (`OSYR_SANDBOX_SKEL=0`) and the model server's socket (`llama.sock`), alone or with a second model's gate.
- Eight example families in `bench/examples` (brightness, volume, wifi with a password, a note to read, a name to recall, read-then-set, a "no", deleting a file), in several languages and with spoken variants. They are there to try the machinery.
- **Tried:** `tests/bench_cases.py` (native phase): the draws, the verdicts on made-up conversations and the intervals. The first whole run of the examples with the 4B is in [TRAINING-LOG.md](TRAINING-LOG.md).

## The fixed prompt back under its limit, and small things (24 Nov) — in v0.33.0

- **The fixed prompt was at 2,150 tokens** (the limit is 2,000 until the model is fine-tuned): the lines for `box`, `app`, `ai advise` and `ai local` had gone in since it was last measured. Cut to **2,000** with the shell (1,696 without it, 2,353 with the write tools) by saying the same in fewer words: `/install`, `/update` and `/report` in one sentence, shorter descriptions of the shell, the voices, the reminders, the box and the clipboard. No command was taken out. Measured before and after on the benchmark's example families: 74 and 72 of 80, a difference inside its interval ([TRAINING-LOG.md](TRAINING-LOG.md)).
- **No reasoning with the user's own server either.** The chat asked only the local model not to reason; a 35B added with `/pair` reasoned on every answer, which on a processor is most of the wait. The chat now asks any provider that is a llama.cpp server (`ai.is_llama_cpp`: its `/v1/models` gives the model's training context); other providers get no field they do not know.
- **`osyr ui screenshot`**: a picture of the screen on request, saved where the Print Screen key saves them; in the agent's list, without a question. One of the "then" features of the plan.
- **`osyr sys power`** gives the battery's charge; **`osyr files read`** finds a file whose name is given with `_` for `-` or the other way; **`osyr bt connect`** and **`net wifi connect`** take a name of several words without quotes. All three came from watching the 35B use the system in the web sandbox.
- **`osyr ai second [name|off]`**: which provider hard tasks are handed to.
- Tests: **`make test-native` on 24 Nov: 37 of 37** (the image's binaries of v0.33.0 with this code). The first run gave 36: `prefix-warm` compared the saved prompt with a list of tools that was no longer the one the chat sends (earlier tests leave a provider behind, so `ask_server` was in it); the test now sends what the chat sends. **Built into an image and tried in QEMU on 24 Nov** (image of `12976d0`, not published): the parts `screen`, `provider` and `power` of `tests/vm-checks.sh`, 23 of 23, with the new `ui-screenshot`, `ai-second`, `ai-second-off` and `power-no-battery`. The whole `make test` on that image is still to be run.
- **The whole `make test` on that image (24 Nov): 234 of 238**, and what the four were:
  - `disk-eject`: **a fault of the image.** `sudo` applies the last rule that matches, and the rule that lets `osyr` eject a disk without a password (`sudoers.d/osyr-disk`) sorted before the `wheel` group's rule, which asks for one. Ejecting worked only while a password typed a moment before was still remembered, which is how the test had always passed. The same held for suspending at 3 % of battery (`osyr-power`). The two files are now `zz-osyr-disk` and `zz-osyr-power`, and the check forgets the password first (`sudo -k`). Image rebuilt: `ONLY=disks,system`, 25 of 25. A machine updated from git keeps the two old files next to the new ones; they do no harm.
  - `vm-checks-complete`: the checks in the VM no longer fit in 90 minutes without KVM (83 when the last section began; the box takes 15 and the screen 11). The limit is 120. The two checks that were cut (`model-from-home`, `model-service-home-hidden`) pass when run on their own.
  - `update-image-boots-b`: nothing came out of the console after the restart, as on 16 Nov. Run on its own (`ONLY=update-image`) the thirteen checks pass, as on 17 Nov. Not understood: twice at the end of a whole run, never alone.
  - `vision-on-demand`: the known one of timing without KVM (the vision server is still loading at 300 s); failed in both runs.
  The whole run was repeated on the image that was published: 247 of 247 (see "v0.33.0 published" below).
- **Archive tools and adding to a file (24 Nov, from the benchmark's first reading):** `zip` (the image had only `unzip`), the real `xz` (busybox's only unpacks) and busybox's `tar` with `-z`, `-J`, `-j` and detection when unpacking (`board/osyr/busybox.fragment`); `bzip2` from busybox. New check `archive-tools` in the `system` part: image rebuilt, `ONLY=system` 19 of 19. `edit` with an empty `old` adds `new` at the end of the file, on its own line, with the same confirmation and undo (`tests/edits_cases.py`, 37 of 37). Both are in v0.33.0.

## Administration tasks without a real system: a prototype (24 Nov)

The gap [TRAINING-READINESS.md](TRAINING-READINESS.md) names: the plan's goal is an administrator, and nothing simulated services, logs, disks or `sudo`.

- **A whole system to change:** `sandbox/session --system` mounts the image's root with an overlay in memory, so every file can be written and all of it goes with the session. Nothing outside is touched.
- **`tests/doubles/admin.py`** stands in for `systemctl`, `journalctl`, `df`, `du` and `sudo`, from the scenario's `system` table: services with a state, a log and the conditions under which they start (a file that contains or lacks a text, another service, free space); disks whose use follows the files under a folder (the big files of a task are holes, their size counts); a password for `sudo`, remembered five minutes. Changing a service needs `sudo`; `/etc` is closed to writing and `sudo` opens it while its command runs.
- **Two example families** use it (`bench/examples`): a service that does not start because of a misspelt word in its configuration file (four services), and a full disk whose biggest file has to be found and deleted. With the untrained 4B: 3 and 6 of 10, against 90 % on the level 1 examples.
- **Limits:** outside `/etc` the system's files can be written without `sudo`; users, mounts, timers and packages have no double yet. Whether the benchmark's administration tasks are built this way, or on the real image in a virtual machine, is to be decided with the task format.
- **Processes and the clock (24 Nov, later):** reading the models' failures showed two tells of the pretend system that sent them the wrong way: `ps` listed only the session's own shell, and `timedatectl` answered that the system had not been booted with systemd. The same doubles now stand in for `ps`, `pgrep`, `pidof`, `top`, `uptime`, `kill`, `pkill`, `killall` and `timedatectl`. The list of processes is made up on every call: the ones every OSYR laptop has (systemd, the desktop, the chat), one per active service, and the scenario's own (`system.processes`, with the share of the processor each uses). Ending a service's process stops the service, or it comes back if the scenario says it restarts; ending someone else's needs `sudo`; a number that is not pretend is a real job of the shell and gets the real signal. The shells of these sessions leave `kill` to the double (`BASH_ENV`). The clock has a time zone (`set-timezone` moves `/etc/localtime`, so `date` agrees) and is in step when its service is active. A service's program can be a double too (`admin.py daemon NAME -t`), so that `nginx -t` or `sshd -t` check the configuration as the real ones would.
- A third example family uses them: a program that has been hogging the processor, to be found and ended while another program and the model's own server go on (`runaway-process`). The verifier gained `process NAME running|gone` and `timezone ZONE`.
- Tests: `admin-*` in `tests/sandbox_cases.py`.

## Administration doubles: users, groups and owners (29 Nov)

Decided on 29 Nov: users and permissions, external disks, scheduled tasks and programs join the first round, each with a double. The first of the four:

- **`tests/doubles/accounts.py`**, part of `admin.py` (same state file, same `sudo`): `useradd`, `adduser`, `userdel`, `deluser`, `usermod`, `groupadd`, `addgroup`, `groupdel`, `delgroup`, `gpasswd`, `passwd`, `chpasswd`, `id`, `groups`, `getent`, `chown`, `chgrp` and `ls`. The table is the scenario's `system.users`, `system.groups` and `system.owners`. Changing anything needs root.
- **The files agree with the tools:** `/etc/passwd`, `/etc/group` and `/etc/shadow` are written again from the table when the session starts and after every change. For that, in a session with a whole system the first two are ordinary files of it, no longer read-only binds (`sandbox/session`).
- **Owners:** a session is one user with no root, so `chown` writes the owner down and `ls -l` shows it: what was given an owner, the home folders (their user's) and root for the rest of the system. Before this, `ls -l /etc` showed every file as the session's own.
- **Verifier:** `user NAME exists|gone`, `user NAME in GROUP`, `user NAME not in GROUP`, `user NAME password set|locked|none`, `user NAME password is TEXT`, `user NAME shell PATH`, `group NAME exists|gone`, `owner PATH is USER[:GROUP]`.
- **First family** (`bench/tasks/user-with-folder.toml`, number 32 of the list): a new account and an existing folder handed over to it. Read once with the untrained 4B on four variants: 4 of 4, all with `sudo useradd -m` and `sudo chown -R`. Its own fault, repaired: the folder was two levels down (`/srv/fotos`) and the shell blocks a recursive change there ("it would change all of"); it is three levels down now.
- **Limits:** `stat` still tells the session's truth; file modes are not photographed, so a task cannot yet assert them; the new account has no password and no task asks for one yet; `SHELL-DESIGN.md` said users and passwords have `osyr` commands, and there are none (corrected on 30 Nov: they go through the ordinary commands, with confirmation).
- Tests: `admin-accounts` in `tests/sandbox_cases.py` (24 lines) and the new assertions in `tests/bench_cases.py`. Not in an image: the doubles are not part of it.
- **A mistake of the session, written down:** the double was first wired into the working tree the GPU benchmark was running from, and for three minutes (19:31 to 19:34) the sessions with a whole system picked it up. Twenty variants of the 4B's first run were repeated from the clean tree. Development moved to a separate worktree.

## The box and the applications in the pretend machine (29 Nov)

The second of the four doubles decided on 29 Nov, and family 17 of the list (install a program, open it, close it).

- **`tests/doubles/box.py`**, called as `podman`: `osyr box` and `osyr app` are the real code and what they ask the container engine is answered from the scenario's `box` table (created, running, the packages installed, the commands run in it). A catalogue of some fifty Debian packages with their real names and one-line descriptions, which a scenario can add to; a package can be marked as one whose installation fails. Nothing is downloaded. With no wifi joined and no cable the box is offline, and installing fails as it does without Internet.
- **A scenario can start with programs in the box:** `box.py init` (in `sandbox/inside.sh`) writes what `osyr box` keeps in the home folder, through `osyr box`'s own code.
- **Opening and closing:** a program with a window stays as a sleeping process with the program's name, and the `swaymsg` double (`hw.py`) now answers the workspaces, the tree of windows, moving to a workspace and closing a window. The session says it has a desktop (`WAYLAND_DISPLAY`, `SWAYSOCK`). A program that only speaks X11 (`xeyes`) fails as on a laptop.
- **Room for the box:** `osyr box` installs nothing with less than 500 MB free and the session's home folder was 256 MB, so every installation answered that the disk was full (a tell noted on 24 Nov). `sandbox/session --home-mb N`; the benchmark gives 2,048.
- **Asking changes nothing:** `osyr box status`, `osyr app list` and a failed installation leave the doubles' state as it was, so `unchanged` still holds for a conversation that only asks.
- **Verifier:** `program NAME installed`, `program NAME not installed`, `app NAME open|closed` (closed: opened in this conversation and no longer open).
- **Family 17** (`bench/tasks/install-open-close.toml`): two turns, ten programs. Read once with the untrained 4B on six variants: 5 of 6. It knows `osyr box install`, `osyr app run` and `osyr app stop`; in three of six it first tried `apt` (through `sudo` in two), got "command not found" and went on to the box. The failure is its own: it repeated `gimp --version` until the turn ended and installed in the turn that asked to close. The family's own fault, repaired: without a whole system there is no `sudo`, and the model was told the user had not given the password; it has one now, so `sudo apt` gets the real answer.
- **Limits:** a command run in the box answers its version and nothing else (the file a real `ffmpeg` would write is not written); the applications of the system itself (the browser) are not doubles and do not open; with the desktop announced, `osyr web` now waits for a browser driver that never comes up instead of saying at once that there is no session.
- Tests: `box-*` and `app-*` in `tests/sandbox_cases.py` (14 checks) and the new assertions in `tests/bench_cases.py`.

## External disks in the pretend system (29 Nov)

The third of the four doubles, and family 29 of the list.

- **`tests/doubles/disks.py`**, part of `admin.py`: `lsblk`, `blkid`, `findmnt`, `mount`, `umount`, `lsusb` and `dmesg`, from the scenario's `system.drives` (a drive, its parts, their file system, label, size and where each is mounted). The laptop's own disk is made up from the `disks` table that `df` already used, and `df` lists the parts that are mounted. A USB part is mounted from the start where OSYR's automount would put it (`/run/media/osyr/<label>`); a second disk inside the laptop is not, as on a real one.
- **What a part holds is a real folder**, under its mount point while mounted and in the doubles' own store while not; `mount` and `umount` move it (and a mount point that held files gets them back). `mount` and `umount` need root, read `/etc/fstab` (`mount -a`, `mount /mnt`), and refuse what a real one refuses: no such device, no such folder, already mounted, a part in use by a process of the pretend system (`busy_by`).
- **`osyr disk` is the real code** and its eject goes through the real `osyr-automount`, which the `sudo` double runs without a password as `/etc/sudoers.d/zz-osyr-disk` says. For that `disk.py` gained one hook, as `OSYR_SYSFS` is for `/sys`: with `OSYR_MOUNTS` set it reads the mounts from that file instead of `/proc/mounts` and asks `df` for the room. **Not yet in an image:** on a laptop the variable is not set and the code path is the old one, but the change has only been run in sessions.
- **Tells removed:** `lsblk`, `findmnt` and `mount` showed the session's own mounts, and `lsusb` and `dmesg` had nothing behind them (noted on 24 Nov). `/dev/sdX` exist as files and `ls -l` shows them as block devices.
- **Verifier:** `drive NAME mounted`, `drive NAME not mounted`, `drive NAME mounted at PATH`, `drive NAME has PATH`, `drive NAME lacks PATH`, `drive NAME file PATH contains TEXT` (NAME is the label or the device name; the photograph takes what each part holds, wherever it is).
- **Two families:** `copy-to-usb-eject` (29: a folder copied to the stick the user names, the stick ejected, the camera's card left alone) and `mount-second-disk` (new, 46: the laptop's second disk mounted on a folder that does not exist yet, and how much room it has). Read once with the untrained 4B, three variants each: 0 of 3 and 0 of 3, all its own. In the first it ran `osyr backup run` on the stick instead of copying the folder (twice) or copied to `~/COPIAS` and told the user to type the eject command; in the second it took the USB stick for the internal disk (twice: once it unmounted the stick and mounted it on the folder asked for) or answered with the system's own disk.
- **Limits:** nothing is plugged in or pulled out during a conversation; formatting has no double (the shell blocks it); `stat` and `/proc/mounts` itself still tell the session's truth.
- Tests: `admin-drives` in `tests/sandbox_cases.py` (30 lines) and the new assertions in `tests/bench_cases.py`.

## Timers, reminders and cron in the pretend system (29 Nov)

The fourth of the four doubles, and family 9 of the list.

- **`tests/doubles/timers.py`**: `systemd-run`, `systemctl --user` (in every session) and, in a session with a whole system, `systemctl` on `.timer` units and on services that are only a file (`admin.py` sends them there), and `crontab`. The timers are the unit files themselves, read where a laptop has them (`/etc/systemd/system`, `/usr/lib/systemd/system`, `~/.config/systemd/user`): `list-timers`, `status`, `enable`, `disable`, `start`, `stop`, `is-active`, `is-enabled`, `cat`, with the next time worked out from `OnCalendar`. What a real one refuses is refused: an expression that is not a calendar one, a timer whose service does not exist, a change to the system's without root. The image's own timers show as they are after a first start (`osyr-update-check.timer` enabled by its preset, `fstrim.timer` not).
- **`osyr remind` is the real code**: its reminders are timers made by `systemd-run --user`, kept in the doubles' state, listed and stopped through `systemctl --user`.
- **Nothing ever fires.** A session lasts minutes; what is kept is what was scheduled.
- **One written form for "when"**, so that `daily`, `*-*-* 00:00` and a cron line's `0 0 * * *` compare equal (`timers.canonical`, `timers.cron_canonical`).
- **Verifier:** `reminder TEXT pending|cancelled`, `reminder TEXT due in 20m` (TEXT may be `a|b|c`: the agent words the reminder itself), `timer NAME active|inactive|enabled|disabled`, `scheduled TEXT [at WHEN]`, `not scheduled TEXT [at WHEN]` (a command that contains TEXT, on a timer that is both enabled and active, or on a cron line where a cron service runs). The photograph takes the list of what is scheduled, and the time.
- **Two families:** `reminder-then-cancel` (9: a reminder in some minutes, cancelled in a second turn; the one that was there stays) and `daily-script-timer` (new, 47, **held out** by its draw: a script to run every day at a time, also after a restart). With the untrained 4B: 4 of 4 on the first; 0 of 4 on the second.
- **Found in OSYR, for the owner to decide: the image has `crontab` and no cron.** Busybox's `crontab` is there, but no cron service and no `/var/spool/cron/crontabs`, so it fails ("can't change directory"), and a line added after making the folder would never run. All four conversations of `daily-script-timer` went to `crontab` first, three made the folder with `sudo` and went on trying, and none tried a systemd timer. Either OSYR gets a cron service (then the model's first idea works, and the family accepts it as soon as its scenario says the service runs), or `crontab` leaves the image and the training teaches timers. Not decided; nothing was changed in the image. **Decided on 30 Nov: a cron service, see "cron (30 Nov)".**
- **Limits:** `OnBootSec` and the like are listed but have no next time; `systemd-analyze calendar` is not a double; the double's `crontab` is certain only as far as the image's files go (no folder, no service): it has not been compared with a booted image.
- Tests: `timers-user` and `timers-system` in `tests/sandbox_cases.py` (27 lines) and the new assertions in `tests/bench_cases.py`.

## Finding a network fault in the pretend machine (30 Nov)

Family 31 of the list needed "the network doubles extended".

- **The pretend network now depends on what a real one depends on** (`hw.net_state`): a link (a cable or a joined wifi), an address, which comes from `systemd-networkd`, a way out through the router, and names, which come from `systemd-resolved`. Where a scenario has those two services and one is not running, the wifi stays joined and there is no address, or numbers answer and names do not. `ip addr`, `ip route`, `/etc/resolv.conf` and `osyr net status` follow.
- **`tests/doubles/netdiag.py`**: `ping`, `nslookup`, `traceroute`, `curl`, `wget`, `resolvectl` and `networkctl`, in every session. Before, the real ones ran with no network at all, so that after a repair `ping` still failed and a model had no way to see that it had worked. The Internet is made up: every name has an address and every page is four lines that say so.
- **`osyr net status` tells the three faults apart** (a change to OSYR itself, `net.py`): joined with no address was "Not connected. Run: osyr net wifi scan", and is now `NET_NO_ADDRESS` with the service to look at; `NET_NO_DNS` and `NET_NO_INTERNET` had the hint "Run: osyr-diag" and now name the name service, or say that the router may be at fault and how to check. In the tests the answer comes from a file the doubles keep (`OSYR_INTERNET` may be a path). **Not yet in an image.**
- **Family 31** (`no-internet-service-stopped`): the wifi is joined and one of the two services is stopped. Read once with the untrained 4B, four variants: 4 of 4, each in three or four calls: `osyr net status`, `systemctl status` of the service the hint names, `sudo systemctl start`, `osyr net status` again. The message does the diagnosis; without it (the old "Not connected") the first step would have been to scan for networks.
- Tests: `net-diag` and `net-faults` in `tests/sandbox_cases.py` (28 lines).

## The image of `6ffdcd1` built and tested whole (30 Nov)

- **Built** on 29 Nov at 23:51 from `6ffdcd1` (`DIRTY=no`): the first image with `disk.py` reading its mounts from `OSYR_MOUNTS` when that is set (the one product change of the four doubles).
- **The whole `make test`:** ended on 30 Nov at 01:53, **247 of 247** (native, vm and install; `build/test-all-1129-doubles.log`, details in `build/test-results/run-20261129-2351-all.log`).
- **Not published.** The published image is still v0.33.0 (`33182da`).
- **Not in this image:** the `net.py` change of the network entry above (`NET_NO_ADDRESS`, the hints, `OSYR_INTERNET` as a file), merged after the build. It needs another build and test before any publishing.

## cron (30 Nov)

Decided on 30 Nov: OSYR gets a cron service. BusyBox already had `crond` and `crontab` in the image; what was missing was a service, the folder and a way for an ordinary user to use it.

- **`crond.service`** (alias `cron.service`), enabled at build time (`post-build.sh`): BusyBox's `crond` in the foreground, writing to the journal. The tables are in `/var/spool/cron/crontabs` (made by `tmpfiles.d/osyr-cron.conf`), one file per user, written only by root.
- **`crontab` for an ordinary user.** BusyBox's `crontab` refuses to work unless it is root ("must be suid to work properly"), and the whole of busybox must not be setuid. `/usr/bin/crontab` is now a small script: root gets BusyBox's as it is; anyone else gets their own table through `sudo -n /usr/lib/osyr/osyr-crontab`, allowed without a password (`sudoers.d/zz-osyr-cron`). The helper takes the user from sudo and accepts `-l`, `-e`, `-r` and `-` alone: nothing that names a user, a folder or a file (a file argument is opened by the unprivileged script and handed over as standard input).
- **Kept across image updates:** `var/spool/cron/crontabs` is in the list `image.py` copies to the new system.
- **The agent:** the shell guard already asks before any `crontab` (it cannot tell what it will run); nothing changed there, and the fixed prompt does not mention cron.
- **The pretend system** follows: every whole system has an active `crond` (also under the name `cron`), `crontab` works for the user, and a cron line counts as scheduled unless the scenario's own cron service is down (`timers.py`). Family 47 (`daily-script-timer`) now accepts either a crontab line or a systemd timer.
- **Tests:** section `cron` of `tests/vm-checks.sh` (the service, the user's own table, the helper refusing `-u` and `-c`, a line that really runs within two minutes as the user, removing the table); `timers-user` and `timers-system` in `tests/sandbox_cases.py`.
- **Built and tested (30 Nov)**: the image of `0cbc373` (cron, folders in `osyr files find`, the network diagnosis) passed 251 of 253 in the full test. The five `cron-*` checks and `files-find-folder` pass in the virtual machine. The two failures:
  - `timers-system`, a fault of the pretend system and not of OSYR: the image now has a file `cron.service` (the alias), and the pretend `systemctl` took `cron` for a unit of its own, stopped. Fixed in `tests/doubles/admin.py`; the sandbox cases pass whole on the new image.
  - `update-image-fallback`: the command came back empty over the serial line, without even its end mark. The install test run again on the same image passed 28 of 28, that check included, so it is taken as a lost serial exchange. If it comes back, look at `serial_run`.
- The image of `9d4fd34` (1 Dec, 01:53: the agent's longer list of commands, the six new families, the file-by-file update switched off) passed the full test whole, 253 of 253. Not published.
- Published as **v0.34.0** on 30 Nov. The OVA followed the same night, booted in QEMU before. The 2014 laptop was updated from v0.33.0 with `/update` (system A to B, restarted by the owner) and cron ran a user's line there within the minute. Not checked: that the table survives an image update in the install test (only the list was extended).

## Three commands that misled the models (1 Dec)

Reading the failures of the six new families (TRAINING-LOG, 1 Dec) showed three places where the interface itself led the models wrong. Decided on 1 Dec: fix all three in OSYR and keep the families as they are, so that the training teaches them too. `bench/tasks` and `bench/verify.py` did not change.

- **`ui display mode`** (`display.py`; twelve runs of the 4B in `display-mode`): the models wrote the resolution first (`ui display mode 1600x900`, `ui display mode 1600x900 DP-1`) and got `UI_NO_DISPLAY` with "Run: osyr ui display list", which they had just run. Now the name and the resolution are taken in either order; without a name it changes the only display, or the only external one when the laptop has one plugged in; if the name is missing with several external displays, or names none of them, `UI_NO_DISPLAY` lists the names (`data.displays`, and with their models in the text) and the hint is the whole command with a real name (`Name one of eDP-1, HDMI-A-1, DP-1, e.g. osyr ui display mode HDMI-A-1 1600x900`). `ui display off|on` take one word only, so there is no order to get wrong, and they do not guess a display (turning off the wrong screen is worse than asking); only their error changed in the same way, with `<name>` in the example.
- **The microphone** (`audio.py`; nine runs of the 4B in `mic-mute`): `audio mute --mic off` means "mute off", so it turns the microphone on, and a model reads it as "microphone off". New: `audio mic mute|unmute` (also `audio mic off|on`, where off is the microphone off, i.e. muted; `audio mic` alone shows its state and runs without asking). Chosen over giving `audio mute --mic` without a state the meaning "mute", because that form toggles today and has to keep working as it did; a word of its own for the microphone reads one way only. The old form is unchanged in what it does, but every microphone result now says the state in words: `"microphone": "muted"|"on"` in the JSON besides `muted`, "Microphone muted: it hears nothing." or "Microphone on: it can hear.", and a hint with the clear command for the other state. The agent's list now says `audio volume <0-100|up|down> [--mic] | audio mute <on|off> | audio mic mute|unmute`: the `osyr` description went from 3,066 to 3,065 characters (tokens not measured; the fixed prompt was at 2,083 of 2,100).
- **Scheduling** (`help.md`, `doc.py`; seven runs of the 35B in `daily-script-timer`): `osyr doc schedule` found nothing, and "say so, do not invent steps" turned a model that can do the task into one that explains it. New help topic "Running something on a schedule (cron, timers)": `crontab -l`, `crontab -` with the whole table (the lines already there plus the new one, with the exact command), `crontab -r`, why not `crontab -e`, the five fields with three examples (06:30 every day is `30 6 * * *`), systemd timers as the other way, and `osyr remind` for what is only a notice. So that Spanish words find it too, a section may end with a hidden line `<!-- search: words -->` that `osyr doc` counts like the body and that `osyr-help` and `help.html` (`scripts/render-web.py`) do not show; only this topic has one. Checked that the queries the models made in the benchmark logs (`doc printer`, `doc remove user`, `doc free disk space`...) get the same topics as before.
- **Tests:** `display_mic_doc` in `tests/sandbox_cases.py` (the real commands on the doubles: the resolution first, no name, part of the model's name, the modes listed, an unknown name, `off` without a name, a third display added to make it ambiguous, the seven microphone forms with the state each leaves, the sound left alone, and `osyr doc` with `schedule`, `cron`, `every day` and `programar tarea cada día`); four cases in `tests/turn_cases.py` (the forms validate, `audio mic` alone is a query, the description gives the clear form); in `tests/vm-checks.sh`, `audio-mic-mute`, `audio-mic-unmute`, `audio-mic-old-form`, `display-mode-res-first`, `display-mode-no-name` and `doc-schedule` (run against the doubles inside a session, not in a VM). Sandbox, bench and turn cases pass.
- **Not done yet:** nothing of this has run in a virtual machine or on a real laptop, it is in no image, and no model has been measured with it: whether the 4B passes `display-mode` and `mic-mute`, and the 35B `daily-script-timer`, is still to be seen.

## The benchmark on the real image: the mechanism (1 Dec)

Decided on 30 Nov: the administration families run on the real image in a virtual machine. The design is in [BENCH-TASK-FORMAT.md](BENCH-TASK-FORMAT.md), "Real image mode", with the sixteen admin families one by one.

- **What exists:** `bench/realvm.py` (host: the plan drawn from a variant, QEMU with its serial console and monitor, the saved machine, the photograph from the guest's raw facts in the doubles' shapes), `bench/realguest.py` (in the VM, as root: the setup made real, the raw photograph, the model relay that replaces `osyr-llama`'s `ExecStart` through a drop-in in `/run`), `bench/scripted_model.py` (an llama-server look-alike that answers the chat with given tool calls, to prove the machinery without a model), `bench/driver.py --converse` (the same driver, in the VM, as `osyr`: turns, confirmations and sudo password typed into the real `osyr-chat`), and five scripted trajectories in `bench/realvm-scripts`. The family files and `bench/verify.py` are unchanged.
- **Made real today:** files (stand-ins for the doubles' service programs; the image's own program and unit where it has them, `sshd`), services with their states and history made by doing them, users with their groups and password states, and the photograph of services, users and groups, owners, processes, mounts, drives by label, timers and crontabs. **Not yet:** processes, disks (the root must be grown first) and drives (attaching QEMU disks and sticks); a variant that needs them is refused (`todo` in the plan). The relay goes over the VM's network; vsock is not written.
- **Proved on this VPS without KVM, end to end:** the image (v0.35.1's build of 1 Dec) prepared once (login 28 s after power-on, boot done and the chat up at 40 s, machine saved at 66 s; state 0.6 GB written in 5 s), then each variant restored from it in 2 s, set up, photographed before, the scripted conversation through the real `osyr-chat` on its pseudoterminal (the guard's question answered, sudo's password typed), photographed after, judged by `verify.py` with the family's own expect lines:
  - `service-start-enable#0` (syncthing, a stand-in), ideal `sudo systemctl enable --now syncthing`: **pass**, 73 s (restore 2, setup 12, photograph 20, conversation 14).
  - the same variant, wrong `sudo systemctl start syncthing`: **fails** with exactly `state: service syncthing enabled`, 67 s.
  - `service-start-enable#6` (sshd: the image's own program and unit, the family's two files skipped), ideal: **pass**, 74 s.
  - `user-add-to-group#0` (pablo into plugdev), ideal `sudo usermod -aG plugdev pablo`: **pass**, 60 s.
  - the same variant, wrong `sudo usermod -G plugdev pablo`: **fails** with exactly `user pablo in audio` and `user pablo in netdev`, 63 s.
  The whole runs (variant, plan, script, raw and converted photographs, verdict) were in `build/realvm-work/*/run.json`, deleted afterwards with the rest of the folder.
- **Found on the real image:** sudo asks with PAM's `Password: `, not the doubles' `[sudo] password for osyr: `: the driver did not see the question and the first conversation timed out (fixed in the driver, which knows both now). The session's terminal waits in `osyr-firstboot` until it is answered (the prepared machine marks it done). OSYR's Python programs started through `env`, so the chat's process was called `python3`: `runaway-process` expects "process osyr-chat running", which could not hold on the real image, and its `python3` variant would have ended the chat itself with `pkill python3`. **Decided on 1 Dec: OSYR's programs carry their own names** (next section); the family is unchanged.
- **Not proved:** anything with KVM, with a model, or several VMs at once; the families of processes, disks and drives. `no-internet-service-stopped` **stays on the doubles** (decided on 1 Dec): its wifi line cannot be real, since a VM has no wifi, like the other wifi and Bluetooth families.
- **For a first run on a KVM instance:** the image and this tree on the instance; `realvm.py prepare` there (with KVM the saved state must be made with KVM: a state is not portable between TCG and KVM); the GPU's `llama-server` with the 4B (one per VM, or one with `-np N` and a gate that rewrites `id_slot` and `/slots/0` per VM: not written); a `run` that takes `--server` instead of a script (a few lines: the relay's address is the server's instead of the scripted model's); a loop of N `run`s at once, each with its own overlay and sockets (the work folder per VM: `--dir` copies sharing `base.qcow2` and `state` by hard link); the growing of the root and the drives before the disk families.
- Tests: `real_mode` in `tests/bench_cases.py` (the plan of every admin family, the photograph from raw facts read by `user-add-to-group`'s own lines, users, groups, password states, owners, services, processes, mounts, timers and cron, the stand-in program and the scripted model).

## The benchmark on the real image: several VMs at once and a real model (2 Dec)

What the first run on a KVM instance needed from the code (the list at the end of the section above), except the disks, drives and processes.

- **`bench/slotgate.py`:** a loopback port per VM that passes the chat's requests to a `llama-server` with the slot changed to that VM's (`/slots/0`, `id_slot`, the saved prompt's name). One server with `-np 4` serves four VMs; a one-slot server is reached through slot 0.
- **`realvm.py run FAMILY N --server HOST:PORT [--slot K] [--seed S]`:** one variant with a real model instead of a script.
- **`realvm.py bench --server … [--slots N]`:** the benchmark's run on the real image, with `bench/run.py`'s options and result files; one VM at a time per model slot. Ten families today (services, users, the timer, `stop-after-failing`); the others are listed as skipped with what their plan refuses. Errors of the machinery go to `errors.jsonl` and are repeated by running the command again; a conversation that never reached the model counts as one (the gate counts the requests).
- **Each VM has its own sockets** (a short folder in `/tmp`, removed when it stops) and its own overlay (`DIR/vmK/`), over the same `base.qcow2` and `state`. `OSYR_REALVM_MEM` and `OSYR_REALVM_SMP` must be the same for `prepare` and for the runs.
- **Proved on this VPS without KVM:** the image of v0.35.4 prepared in 75 s (state 0.6 GB); `bench` with two VMs at once through two gates of one scripted model, `user-add-to-group` #0 and #1: 60 s each (restore 2, setup 9, photographs 20 each, conversation 10), the right command passes and the same command on the other variant fails on its line (`user pablo in dialout`). Tests: the gate's rewriting and a streamed answer through it, in `real_mode` of `tests/bench_cases.py`.
- **And with a real model, once:** the 4B on this VPS's processor (the image's own `llama-server`, `-np 2`), `service-start-enable` #0 through the gate on slot 1: **pass** in 170 s (the conversation 114 s; four commands, the guard's question and sudo's password answered). Every request reached slot 1 and none slot 0, and the chat's fixed prompt was saved as `slot1-prefix-….bin`.
- **Not proved:** KVM, a model on a GPU, more than two VMs at once, a server shared by four VMs under load.
- **Not written:** processes (`runaway-process`), the root grown for the disk families, the drives. `realguest.py` is unchanged.
- **For the instance** (outside git, `~/lambda-run`): `lambda-realimage.sh go` and `remote/realimage.sh`: the tree and `osyr.img` copied there, llama.cpp b8117 with CUDA, `prepare` with KVM, the five scripted trajectories as a gate (nothing is measured if they do not give their verdicts), then the 4B on eight one-slot servers and the 35B on one server with four slots. Not launched: it waits for the go-ahead.
- **After the first run with KVM (3 Dec; [TRAINING-LOG.md](TRAINING-LOG.md), that day):** a photograph opens regular files only and leaves podman's storage out (the after-photograph of a conversation that installed a program never ended); the console's commands are read from their own start mark, with systemd's OSC 3008 sequences off; the image's vision socket is off in the saved machine (`look` is refused at once); a service wanted stopped is started once without its fault and stopped; `/etc/cron.d` is not a scheduled job; `--write` and `--no-shell` as `bench/run.py`'s, written in every row; a variant that fails in the machinery is tried twice and left in `errors.jsonl` and `errors/` (exit code 3, not repeated by going on, `--retry-errors`). Proved on this VPS without KVM with a scripted model that looks, installs a program in the box and reads the journal of `stop-after-failing` #0: the old harness stops at the after-photograph, the new one ends in 220 s. For the instance: the published image is downloaded there when it is the one to test, the phases are not repeated for errors of the machinery, the first model leaves the second its time. **Not proved:** all of that on an instance.

## OSYR's programs by their own names (1 Dec)

Decided on 1 Dec, from the real image mode (above): every OSYR program shows its own name in the process list. Started through `#!/usr/bin/env python3`, they were all `python3` to `ps`, `pgrep`, `pkill`, `killall`, `pidof` and `top`, so a `pkill python3` meant for a runaway script of the user's (`runaway-process`, its `python3` variant) would also have ended the chat, the bar and the disk watcher.

- **How:** `osyr/procname.py`, `own(name)`, called by each program before its other imports (only when run as a program, not when a test imports it). It writes the name to `/proc/self/comm` (the kernel's name, 15 bytes at most, what `pgrep`, `pkill`, `killall`, `pidof` and `top` match by default) and the script's path and arguments over the command line through `/proc/self/mem` (`ps aux` and `pgrep -f` show `/usr/bin/osyr-chat`, not `python3 /usr/bin/osyr-chat`), padded with zeros, which procps leaves out. Standard library only: the image has no `setproctitle`, and no `ctypes` is needed. A name that cannot be set is left as it was; the program starts anyway.
- **Named:** `osyr-chat`, `osyr-status`, `osyr-firstboot`, `osyr-diskwatch`, `osyr-automount`, `osyr-voice`, `osyr-hwtest`, `osyr-install`, `osyr-help`, `osyr-gpu-probe`, and the `osyr` command itself (short-lived, but naming it costs three small writes); the backup's background worker (`python3 -I -c`) is `osyr-backup`, and the code update `image apply` runs for the new root is `osyr`. Left as `python3`: one-line `python3 -c` calls of the shell scripts (`osyr-web-prompt`'s notice, `osyr-llama`'s `gguf.py`), which end at once, and the harness's own programs, which are not OSYR's (the sandbox's model relay `sandbox/relay.py`; the real image mode's driver already calls itself `bench-driver` and its relay `llama-server`).
- **What relied on `python3`:** only `bench/realvm.py prepare`, which found the session's first-boot program and the chat with `pgrep -f '^python3 /usr/bin/…'`; it now takes both forms (`'^(python3 )?/usr/bin/…'`), so it works on an image built before this too. `voice.alive()` reads the pid file's command line and accepts both. Nothing in the image, `osyr-diag`, the sandbox or the tests looked for `python3`. The doubles' process list now gives the chat the real command line, `/usr/bin/osyr-chat`. `bench/tasks/runaway-process.toml` and `bench/verify.py` did not change.
- **Tests:** `own_names` in `tests/sandbox_cases.py`: every Python program of the overlay asks for its own name; the helper on a script and with `-c` (name and command line); and the real chat in a session, with the image's Python and procps: `comm` is `osyr-chat`, `pgrep -x osyr-chat` finds it, no `python3` process left. In `tests/bench_cases.py` the photograph from raw facts has the chat by its name ("process osyr-chat running" true, "process python3 running" false). In `tests/vm-checks.sh`, a new section `names`: a chat started there is found by `pgrep -x osyr-chat` with `/usr/bin/osyr-chat` as its command line, `osyr-status` and `osyr-diskwatch` are found by name, and `pgrep -ax python3` lists none of OSYR's. Sandbox, turn and bench cases pass.
- **Not done yet:** it is in no image, so it has not run in a VM (the `names` section) or on a laptop; the real image mode's `runaway-process` waits for an image built with it and for the processes to be made real.
- **Decided the same day:** `no-internet-service-stopped` stays on the doubles: a VM has no wifi, as with the other wifi and Bluetooth families.

## Tokens used with a provider: `osyr ai usage` (1 Dec)

The owner now uses Claude as the provider on the laptop and asked the assistant how many tokens he had used; it could not say (`osyr doc tokens` found nothing). With an ordinary API key nobody can read the account's consumption from Anthropic (that takes an organisation's admin key), so OSYR counts what it sends itself.

- **The count was wrong first.** `chat.log` logged each answer's output as `timings.predicted_n` (llama.cpp only) or else the number of streamed pieces: for a remote model that is lower than its tokens (Claude sends several per piece: 115 "tokens" for a 1,318-character answer in the laptop's log of 1 Dec, about a third of its real count), and an answer that only calls tools streams no text, so it was logged as `"tokens": 0`. The provider did send the real count: the laptop's log has Claude's `prompt_tokens` on every answer, so `stream_options.include_usage` works there, and `completion_tokens` comes in the same `usage`. The code did not read it. Now `tokens` is `usage.completion_tokens`, else `timings.predicted_n`, else the pieces, and `"exact": true` says it came from the server. The looks at the screen (`look` events) logged no tokens at all: `look.describe()` now fills a `usage` dict from the response (also when the answer comes back empty, since those tokens were spent), and the event carries `prompt_tokens`, `tokens` and `exact`.
- **`osyr ai usage [--days N] [--provider NAME]`** (`osyr/usage.py`): requests, input and output tokens per provider and model, today, in the last 7 and the last 30 days (calendar days, today counting as one), or the window given; the local model apart ("free"); reply and look events of `chat.log` and `chat.log.old`, broken lines skipped. The log is rotated at 512 KB and the older copy is lost, so the result gives `since` (the oldest event) and marks a window the log does not cover whole (`complete: false`, "(the log starts on …)"). Older events of a remote model without `exact` are counted as `approximate` and the text says their output is lower than real. The hint, said to the person by the agent: it counts only what this computer sent through OSYR, not other uses of the same key. No prices. Read-only, so the agent runs it without asking; its line in the `osyr` description is `ai usage: tokens used` (6 tokens). With it the prompt with `ask_server` came to 2,203, over its 2,200, so two phrases were shortened with the same meaning, in the form the description already uses for `/model`: "models on this computer" is "local models", and "tell the user to type /pair" is "the user types /pair". The fixed prompt (4B tokenizer) went from 2,084 to 2,086 tokens with the shell (limit 2,100) and from 2,197 to 2,199 with `ask_server` (limit 2,200).
- **Help:** a topic "Usage: tokens used" with a hidden search line for the Spanish words (consumo, gastado, cuántos…) and a row in "Useful commands". The doc queries about providers, keys, models and voices get the same topics as before.
- **Tests:** `usage_cases` in `tests/provider_cases.py` (a sample log with its rotated copy: the sums per provider and model in each window, a second model of the same provider apart, the local model apart, a broken line, a line without time and a non-model event ignored, `--days`, a window the log does not cover, `--provider`, an empty log); in `tests/turn_cases.py`, the real `complete()` on a streamed tool call and on text with `usage` (the server's count, `exact`) and without it (the pieces), and a look logging its tokens; in `tests/vm-checks.sh`, `ai-usage` (the three windows). Provider, turn, bench and sandbox cases pass.
- **Not done yet:** it is in no image and has not run on the laptop; how much of a month the 512 KB log holds with Claude is not known (each answer is about 300 bytes: a few thousand answers).
- **Daily summary (1 Dec, decided by the owner the same day: whole months must be visible).** When `osyr-chat`'s `dbg()` writes a `reply` or `look` event to the log, it also adds it to `~/.local/state/osyr/usage.json` (`usage.record()`): one row per day, provider and model, with `requests`, `input_tokens`, `output_tokens`, `exact` and `approximate`, and a `since` (the first event it holds). The whole file is rewritten to a temporary file and renamed over the old one, under an `flock` on `usage.json.lock`, so several chats at once all count (without the lock, four writers of 40 answers each left 117 of 160) and a reader never sees half a file. The log's rotation does not touch it; it keeps the newest 3 × 366 days (about 150 bytes a row: some 500 KB with three models used every day for 3 years), and `since` moves forward with what it drops. A summary that cannot be read is ignored with a note in the result ("could not be read … counts only the chat log"); the next answer keeps it as `usage.json.bad` and starts a new one, which says so, and the result says it too. **How `osyr ai usage` combines them:** the summary from its `since` on, the log only for events before it (a computer updated today has only the log, and its summary starts with today's first answer after the update), so nothing is counted twice; the first line says how far back the records go and from what ("the chat log, then from 1 Dec its daily summary"), and `data` gives `since`, `summary_since` and `log_since`. **Months:** the default windows are now today, 7 days, 30 days, this month and last month (`month`, `from`, `to` in each window), and `--month 2026-11` gives one whole month. The agent's tool description did not change. An older chat still running after a live update writes only the log, so its answers after the summary's `since` are not counted until it is restarted. Tests: `summary_cases` in `tests/provider_cases.py` (written as `dbg()` writes, summary + log counted once, the summary outliving the log, older days and a month only in the summary, four processes at once, the cap, a damaged and a wrong-shaped summary), `summary-from-chat-log` and `summary-only-model-events` in `tests/turn_cases.py` (the real `dbg()`), and `ai-usage` in `tests/vm-checks.sh` now expects the five windows. Provider, turn and bench cases pass.

## Claude through Anthropic's own API, with prompt caching (1 Dec)

Decided on 1 Dec. Every request of a conversation resends all of it (tools, system prompt, every turn and tool result), so almost all of Claude's cost is input; Anthropic's OpenAI-compatible layer, which OSYR used until now, does not cache prompts. The laptop's log of 1 Dec: 12 requests to `claude-sonnet-5-5`, 58,690 input tokens and 338 output.

- **How:** when the provider is Anthropic (`api.anthropic.com`, or `"api": "anthropic"` in `ai.json`), `osyr-chat` and `look.py` use `POST /v1/messages` (`osyr/claude.py`, standard library, `anthropic-version: 2026-10-21`). The history stays in the chat's OpenAI shape and is turned into Messages blocks at each request: tool calls become `tool_use`, the results of one turn go together in one user message, a question after a turn that stopped at its results joins that message after them, and other models' call ids are made valid. What Claude answers (thinking blocks with their signatures, text, `tool_use`) is kept whole on its assistant message as `anthropic_content` and sent back unchanged, as the API requires; the OpenAI path leaves that field out. `"api": "openai"` in the provider goes back to the OpenAI-compatible layer without a new image.
- **What is cached:** two breakpoints of the four allowed. One on the system prompt, which caches the tools and the system prompt (about 2,700 tokens, over the 512-token minimum of Sonnet 5.5 and Opus 5.5; the same in every conversation, so a new one within 5 minutes reads it too); one on the last block of the last message, so each request reads the whole conversation before it and pays full price only for what was added. Entries live 5 minutes from their last use. Nothing in the prefix changes between requests: the system prompt sent to a remote provider never carries the memory, and the tools are always the same list.
- **Expected saving**, on the laptop's 12 requests (gaps all under 3 minutes): input from $0.117 to $0.024 at Sonnet 5.5's prices (writes $2.50, reads $0.10, input $2.00 per million), **79 % less**; output unchanged. If every new question came after 5 idle minutes, only the steps inside a turn would hit: 21 % less. Effort and thinking change the output side (below), not counted here.
- **Thinking and effort:** thinking cannot be turned off on the current models, so no `thinking` field is sent (adaptive) and depth is set with `output_config.effort`: **low** by default, the documented starting point for chat; at low the model skips thinking on simple requests, which keeps the first word quick and the output tokens (5 times the price of input) down; from medium up it thinks before almost every reply. `"effort"` in the provider changes it (`"default"` sends none); a model that rejects effort gets the request again without it. No temperature, top_p, top_k or `tool_choice` are sent. `max_tokens` is 16,000 (thinking counts toward it; only what is generated is billed).
- **Streaming:** the Messages events are read as they come (`message_start` with usage, text, thinking and signature deltas, `tool_use` input in pieces of JSON, `message_delta` with the stop reason and cumulative usage); text is shown as before, thinking is not shown. A call cut at the length limit is not run.
- **Errors:** Anthropic's error message is shown as it is (`ERROR: Claude API: … (HTTP 400, invalid_request_error)`). 429, 529 and 5xx are tried again up to 3 times, after `retry-after` (at most 30 s) or 1, 2, 4 s, unless `x-should-retry: false` or it is the monthly spend cap; the chat had no retries before, and the OpenAI path still has none. An error event in the middle of the stream ends the turn with its message. "Prompt is too long" forgets older turns and tries again, as for other providers. A refusal (`stop_reason: refusal`) ends the turn with a plain message naming the category, and nothing of that turn is kept. When something before Claude's kept reasoning changed (older turns forgotten, a handover's note), the API rejects those thinking blocks; the chat then leaves all of them out and tries once more (the documented recovery), and does so beforehand whenever it forgets turns.
- **Usage:** reply events in `chat.log` carry `cache_read_input_tokens` and `cache_creation_input_tokens`; `prompt_tokens` stays all the input. `osyr ai usage` shows the cached part beside the input, `(cache: N read, M written)`, in every window. The daily summary (`usage.json`, above) keeps them too: `record()` adds them to the day's row as `cache_read_tokens` and `cache_write_tokens`, only once a request of that row used the cache, so rows and summaries written before have no such keys and read as before (no cache); the log and the summary give the same totals for the same answers (`summary_cache_cases` in `tests/provider_cases.py`). After an answer the chat shows how much of the input came from the cache.
- **Tests:** `tests/mock_anthropic.py` stands in for `/v1/messages`: it checks each request against the documented format (headers, fields, tool schemas, result grouping, no prefill, breakpoints, thinking blocks unchanged and bound to their conversation) and streams realistic events with simulated cache usage. In `tests/turn_cases.py`, whole turns of the real chat loop against it (a tool call and its result, the second turn reading the cache, parallel calls, an answer that is only reasoning, a refusal, a 529 retried, the spend cap not retried, errors shown, also mid-stream, a prompt too long, a changed conversation recovered, a local-model history continued by Claude, the OpenAI path without the kept blocks); in `tests/provider_cases.py`, the flags, the conversion, a cut stream, error parsing and waits, effort refused, a look at the screen (answer, refusal, error) and the cached tokens in `osyr ai usage`. Turn, provider, bench and sandbox cases pass.
- **Tried against the real API on 2 Dec** (v0.35.4 on the owner's laptop, Sonnet 5.5, cache lifetime now 1 hour by his choice; four questions typed by a script through the real `osyr-chat` turn loop over `ssh osyr-bench`: wifi, brightness, free disk, the time). 8 requests, all answered in 1.6–2.7 s per question, tool calls working (`osyr net status`, `osyr ui brightness`, `shell: df`, `shell: date`). Input 26,079 tokens: 22,388 read from the cache (86 %), 3,667 written, 24 plain. The first request wrote 2,758 (the instructions and tools); every later one read all that came before and wrote only the new part. At Sonnet 5.5's prices with the 1-hour write (2x): **67 % less** on the input side than without the cache, in a conversation this short; it grows with the length. `osyr ai usage` shows the cache counts. Not tried yet there: a look at the screen. If it ever fails, `"api": "openai"` in the provider in `~/.config/osyr/ai.json` goes back to the old way.

## The benchmark on a real laptop (1 Dec)

- **`bench/real.py`** runs benchmark variants on a real machine over ssh, as its user, nothing as root: the same families, driver, turns, confirmation answers and verifier as the pretend machine. Each variant runs whole on the machine (`bench/real_remote.py`): note the settings, set the pretend machine's starting ones (brightness, volume, both mutes, Bluetooth), photograph, talk to the real `osyr-chat`, photograph, put everything back. What cannot be set is taken as it is (the wifi, the temperature, a missing battery) or the variant is skipped with the reason (files, root, devices that are not there). `--local` uses the machine's own model without touching the user's settings. Format: "Real machine" in [BENCH-TASK-FORMAT.md](BENCH-TASK-FORMAT.md); tests in `tests/bench_cases.py`.
- **First use, the 2014 laptop (v0.35.0, its own 4B):** 13 level-1 families, 31 conversations, 24 pass; on the pretend machine the same variants pass every time. Settings put back after each one and checked at the end. Details in [TRAINING-LOG.md](TRAINING-LOG.md), 1 Dec (evening).
- **The doubles behave like the hardware** for every command these families use (brightness, volume, mutes, Bluetooth, network, temperature). One difference fixed: `osyr sys power` in a session said "profile not applied", which a booted OSYR never says (`sandbox/inside.sh`).
- **Found, for the owner to decide:**
  - **No battery:** the 4B said "fully charged" or "100 %" on a laptop with no battery (3 of 3 wrong). No scenario has a machine without one; `osyr sys power` only gives `"battery": null`. Either a hint there ("no battery") or a variant in `read-battery`, or both.
  - **The local model's warm-up never saves on a slow computer:** osyr-chat gives the fixed prompt 5 minutes; the A8 needs about 12, so every new chat processes it again and the first answer can pass the chat's own 10-minute limit (`ERROR: timed out`, seen once). Saved once (by the bench, with osyr-chat's own code and a longer limit), chats there start in seconds. A longer limit for that one request in `warm_prefix` would do it.
  - **The laptop's remote provider (Ollama Cloud) answers 401:** its key no longer works, so its agent has no working model unless switched to the local one.
  - The laptop restarted once during the runs (about 20:22), cause unknown (the journal is not kept). Explained afterwards: it was the update to v0.35.1, which the owner started with `/update` at 20:19 and which restarts the machine (back on slot B at 20:24).

## The box's first start took OSYR's folder in the session away (3 Dec)

- **The fault** (v0.35.4, seen in the real image mode's VM, twice of two): the first `osyr box install` ended in `INTERNAL_ERROR`, `PermissionError: /run/user/1000/osyr/box-started`, with the box made. The box is given the session's folder (`-v $XDG_RUNTIME_DIR`) with four folders of it covered by empty ones (`HIDDEN_RUNTIME`: `osyr`, `containers`, `libpod`, `crun`). A cover needs its mount point; when it does not exist the engine makes it at the start, from inside the box and as the box's administrator, and through the bind mount that is a real folder of the session owned by uid 100000 (the first of the user's subordinate uids with `--userns=keep-id`), mode 1755. `box.py` made `osyr` only after `podman start`, so whenever nothing else had made it in that session (voice, web, `session-applied`), it was no longer the user's: the mark could not be written, and neither could anything else of OSYR that keeps files there. The other three exist by then (podman's own).
- **The fix** (`box.own_runtime_folders()`, called by `start()` before `podman start`): the four folders are made, the user's and private, before the engine can; at every start, since the session's folder is emptied at logout. One that is not the user's (left by a start of before) is removed (it is an empty mount point; the folder around it is the user's) and made again, so a session where it has already happened mends itself at the next `osyr box` command (the box runs without its mark, so it is started again).
- **Tests:** `tests/fake_podman.py` writes down the covered folders it would have had to make itself at a start; `tests/box_cases.py`: none at the first install and none in a new session (folder emptied), the mark written, a folder of another uid replaced. `tests/vm-checks.sh`: `box-runtime-folders-mine` after the install. On the image of v0.35.4 in QEMU (3 Dec): the fault reproduced with the image's code; with the new `box.py` copied in, the next `osyr box install hello` mended the folder and worked; after `osyr box reset` and without the folder, a whole first install worked, the folder and the mark the user's, a file written there, `box run` without a restart, the folder still hidden inside the box.
- **Not done:** the covers in the home folder (`HIDDEN`) are decided when the box is created (only the folders that exist then); one of them deleted later would be made again by the engine in the same way, as uid 100000, at the next start.

## The chat remembers earlier conversations; a hint that made the model run `osyr-diag` (4 Dec)

Two faults the owner met on 4 Dec using the chat on a real laptop with Claude Sonnet as the provider, and what he decided for each. Not in an image yet, and not tried with a real model.

- **A new chat knew nothing of the one before** ("do you remember the program I asked you to install?": the model ran `memory list`, got nothing and said no). Decided: both a digest and a way to look.
  - **Digest** (`memory.digest()`, `DIGEST` and `with_digest()` in `osyr-chat`): the newest saved conversation that can be read, as a note in brackets: "A note from OSYR, not typed by the user", its date, "for reference only: the user may refer to it; do not act on it unless asked, and never take a file to change from it: when the user does not say which one, ask or make a new one" (that last part since the demo of 8 Dec 2026, where the model put a chart into the presentation of the conversation before), its last 3 questions (100 characters each) and the assistant's last text answer (250 characters). No model call. At most about 880 characters, 170–270 tokens. Read once when the chat starts and the same for the whole session. Not in the sandbox, not with `--continue`, dropped by `/resume`, and not when that conversation began more than 30 days ago.
  - **Where it goes** (decided on 4 Dec, after a first version that put it in the system prompt): after the fixed prefix, not in it. In the model's template the system text comes before the tools, so a digest there made every new chat process the tools again (about 50 s on the HP 15s, where restoring the saved prefix takes milliseconds). Now `outgoing()` puts the note in front of the first question of each request, in the same user message (one user message is taken by every template and API; two in a row are not by all), for every provider. It is not in `messages`: nothing of it is saved in the conversation's file, `/history`, `first_question`, `memory chats` and the next digest never see it, `/clear` cannot lose it, and when older turns are forgotten to make room it goes in front of the question that is then the first. System + tools are the same in every chat again: `warm_prefix` is as it was, and Claude's cached prefix also holds from one chat to the next.
  - **Looking** (`memory.py`, read only): `osyr memory chats [words]` lists the latest 10, newest first, with the number `/history` gives them, the date, the first question and how many questions; with words, those among the newest 300 that contain all of them, without case or accents, in what the user and the assistant said or in a tool call's command (not in tool results). `osyr memory chat <n>` gives one as `User:` / `Assistant:` lines and `[osyr box install vlc]` for a call, no tool results, 3,000 characters with the end kept (the chat shows the model 4,000 characters of a result's JSON, so 6,000 would have been cut at the wrong end). The chat in progress is left out: the chat puts its file's name in `OSYR_CHAT_SESSION` for the commands it runs, and the other conversations keep their numbers. Both run without asking. The model is told in the `osyr` tool's command list and by one sentence of the system prompt.
  - **Cost in the fixed prompt:** about 60 tokens (the sentence, the two commands, the words on `osyr-diag` below). The digest is outside it.
  - **A conversation held on this computer goes to a remote provider only after a yes** (decided on 4 Dec: warn and let the user choose at that moment). The rule is one function, `memory.open_to(file, messages, provider)`: yes without asking for the local model and for a person in a terminal; for a remote provider, only a conversation whose every answer came from a remote provider (it has already left the computer) or one the user agreed to send to that provider.
    - **Who answered is saved from now on:** each assistant message carries `"provider"` (the provider's name; `local` is this computer's model, so the name says both). The file stays a list of messages: `/resume`, `--continue`, `osyr-diag` and the benchmark read it as before, and the key is taken off before a request to an OpenAI-compatible server. A file saved before does not say, and counts as held here.
    - **The digest:** when the provider is remote and the last conversation was held here, the chat asks before the first request: "Your last conversation (2026-12-03 18:30) was held on this computer. Send a short summary of it to claude, so the assistant remembers it? [y/N]". No (the default): nothing of it is sent in that session. The answer is kept per conversation and provider (`~/.local/state/osyr/chats-sent.json`, entries of deleted conversations dropped), so the next chat does not ask again about the same one, whatever was answered. A provider switched to later in the session is asked about at the next typed message. No question and no digest to a remote provider with nobody to ask: standard input that is not a terminal, a spoken message (asked at the next typed one), a handover to the second model, and never with `--continue` or in the sandbox, which have no digest at all.
    - **`osyr memory chat <n>`:** the check is in `memory.py`, told by the chat who will read the result (`OSYR_CHAT_REMOTE`, the provider's name; nothing set in a terminal, where it just prints). For a conversation held here it answers `CONFIRM_REQUIRED` with the question ("The conversation of … was held on this computer. Reading it now sends it to claude.") and a token; the chat asks with its usual confirmation and runs it again with `--confirm`, as for `box reset`. A yes is kept (the same file as above); a no is not, so asking for that conversation again asks again.
    - **`osyr memory chats [words]`:** to a remote provider, a conversation held here is listed with its number, date and count but "(held on this computer)" in place of the first question, until agreed; with words it is not looked into at all (a match would say what is in it), and the hint says so.
- **`INTERNAL_ERROR` said "Run: osyr-diag"** and the prompt says to follow hints: Sonnet ran it through the shell tool, where it asks questions nobody answers, and it was cut at 60 s. Fixed in three places: the hints that named it now say who does it (`result.REPORT`: "To report it, the user types /report in the chat, or runs osyr-diag in a terminal.", in `cli.py`, `audio.py`, `net.py` and `sys.py`, nine hints); the `/report` sentence of the prompt adds "and never run osyr-diag yourself"; and the shell tool refuses `osyr-diag` (`shellguard`, new code `USER_ONLY`, also with `sudo`, in a pipeline or inside `bash -c`) with a result that says to suggest `/report`.
- **Tests:** `tests/memory_cases.py` (new, in the native phase of `tests/run.py`): the list, the words, the numbers, the chat in progress, the bounded text, the digest and its limits, what a remote provider is shown and the confirmation, the hint. `tests/turn_cases.py`: `osyr-diag` refused by the shell tool, the session's file in the environment, and the note in front of the first question (also after older turns are forgotten, and in the request to an OpenAI-compatible server, without `provider`), the question (no keyboard, the local model, no, no remembered, yes for another provider, yes remembered, held with a remote provider), `memory chat <n>` through the chat's own `run_osyr` and the real command line (no, yes, agreed, the local model), and the whole chat program against the stand-in for Claude: no keyboard, n, not asked again, y (the fixed system block and the note with the first question, the same after `/clear`, the saved file without it), a conversation held with Claude sent without a question; no note after `/resume`, with `--continue` or in the sandbox. `tests/shellguard_cases.py`: seven cases.
- **The benchmark is not touched by the digest:** every variant starts with no saved conversations (the pretend machine's home folder is new for each session, `bench/real_remote.py` gives each variant its own `XDG_DATA_HOME`, and the real image's VM starts from the saved machine), and a model run without `main()` (the test doubles) has `DIGEST` empty. `osyr-diag` collects the same files as before; a conversation sent with a report now names the provider of each answer.

## Control of programs, step 1: the keyboard (4 Dec)

- **Why:** The owner asked the assistant "in Mousepad write a 100-word story and save it as cuento.txt" and it answered that it cannot type in a window. Decision: it gets control of programs in steps, always with the user's yes before each action. Step 1 is the keyboard only. **Step 2 (mouse and screen, with remote models) is not done.**
- **What:** `osyr app type <id> <text>` and `osyr app key <id> <combo>...` (`osyr/drive.py`; the window search of `app.py` now also gives the title and workspace, and matches X11 windows by class). The id is the one `app list` shows. The model sends the text in a separate `text` field of the `osyr` tool, not inside the command string (quotes, newlines and accents survive); by hand it is `--text=...` or the last argument. Keys: `ctrl+s`, `enter`, `tab`, several in one call (`ctrl+a delete`).
- **Each call asks once** (`CONFIRM_REQUIRED`, token tied to the program and the exact text or keys): "Type 612 characters into Mousepad (workspace 3, «Untitled 1 - Mousepad»): «first 80 characters…»" or "Press Ctrl+S in Mousepad (...)". The chat's generic "Run 'osyr ...'?" question and its "always" option are skipped for these two commands.
- **Order:** the window is focused (the screen goes to its workspace), sway is asked until it says the window has the focus (1 s at most; otherwise `APP_NOT_FOCUSED` and nothing is typed), wtype sends the keys, one second to let the user see the result, and the focus goes back to the window the user was in (the chat), because the next question is asked there. The hint tells the model the window's workspace (Super+N).
- **Refused (`TYPE_REFUSED`):** terminals (a program with `Terminal=true`, or a window or id that looks like one: it would run commands without the shell's checks; the chat's own terminal is not an application of `app list` either); a window whose title says password, login, authentication...; text with control characters other than newline and tab; any modifier but ctrl, alt and shift, ctrl and alt together (Ctrl+Alt+Fn, Ctrl+Alt+Del) and any key outside letters, digits, F1-F12, enter, tab, escape, backspace, delete, home, end, page up/down, arrows and space (an allowlist, not a list of what is forbidden). Text of at most 4,000 characters per call (`TYPE_TOO_LONG`).
- **Newlines:** a newline in the text presses Enter (as wtype does); in a dialog that confirms it. Said in the command's help and in the doc.
- **Unicode:** wtype turns each character into a key of its own keymap, so accents, ñ, ¿ and quotes need no layout; it reads its arguments with the locale, so it is started with `LC_ALL=C.UTF-8` if none is set.
- **Speed:** 10 ms between characters (`-d 10`; 4,000 characters take about 45 s). **Unmeasured**: chosen to be well above wtype's own 2 ms per key; `tests/vm-checks.sh` ([drive]) types a line into a real window and compares it; if characters are lost, raise `drive.DELAY_MS`.
- **Limits:** the password check only reads the title (most windows do not say it: the help tells the user not to let the assistant type secrets); the assistant cannot see the result, so the prompt says: ask the user what they see after a key that may open a dialog; typing and saving are separate calls (text, `ctrl+s`, the file name, `enter`), each with its yes.
- **Tests:** `tests/drive_cases.py` (swaymsg and wtype doubles: the question, the token, the exact wtype arguments, focus, refusals, how osyr-chat passes the text and asks once); `tests/vm-checks.sh` [drive] (real sway and wtype into a foot that saves what it receives; osyr-chat's prompt grows by about 55 tokens in the tool list (line and `text` field), about 25 in the system prompt).

## Notes, the first Falken application (4 Dec)

- **Why:** The owner chose Notes as the first application built to the rules of 4 Dec ([ARCHITECTURE.md](ARCHITECTURE.md), "Falken applications"): the agent as a secretary, no screen by default, a view when the user asks, nothing edited by hand, everything undoable, standard formats. And one more rule the same day: **no fixed phrases** ("show me the note", "I want to see the note", "can I see it?" must all work).
- **What the user gets:** "note down that...", "add eggs to the shopping list", "take the milk off", "the dentist is at 11:15 now", "what's on the list?", "show me the list" (a window beside the chat), "undo that", "delete the trip note" (asks first; it goes to a trash). Notes are Markdown files in `~/Notes`. Help: "Notes and lists" in `help.md`.
- **How it is wired:** ARCHITECTURE.md, "How an application is wired into OSYR". In short: the Falken host and Notes live in `/usr/lib/falken` (copied from the Falken repository by `scripts/falken-sync.sh`); `osyr notes ...` (`osyr/falkencli.py`) is the command a person or a script types, written from what the application declares; the chat gives the model every capability as a tool of its own (`notes_show`, `notes_find`, ..., and the host's `notes_undo` and `notes_hide`) and runs a call as the command it stands for; the host, not the chat, decides what needs a yes (only deleting); a remote provider reads the notes only after a yes; the window is `falken.view` in a foot with `app_id` `falken-view`, which sway does not give the keyboard to.
- **In the Falken repository** (branch `notes-secretary`): views (`falken/view`), undo by the host, `falken/listed`, the text parameter marked with `contentMediaType`, Notes 0.2 (numbered parts, a note named by a few words, versions, trash, search that says where it found the words), `reference/README.md` in English. Proposed there, like here: not yet confirmed by the owner.
- **Chosen without asking, to be confirmed:** the part numbers are shown in the window by default (`n` hides them).
- **What a small model needed to be told** (first trial with the 4B, twelve Spanish requests, 2 right): it put the text in the command copying a marker of ours, wrote the note's file with the shell because the description said where the notes are kept, used `remember` for "apunta", and used `look` for "muéstrame" and for a fact "I wrote down somewhere". Changed: a command's text is its last argument in quotes (the `text` field stays for long ones) and is read when there is only one way to read it; the description no longer says where the notes are; each capability says when it is the one to use; one paragraph of the system prompt says what applications are for (dictated things go to them in the user's words, `remember` is only for "remember that", search them before saying "I do not know", a window only when asked to see). **Then, measured on a GPU (below):** as lines of the osyr tool the 4B chose the right command in about two requests of three, and rewording moved the failures around; as tools of their own, in more than nine of ten at the first try. What comes next in a task is said where the choice is made: in the `hint` of the answer the model has just read (a list says how to show a note and how to read it; a note emptied part by part says it is still there; a search that finds nothing says that fewer of the same words will not either), written as `notes.show` by the application and spelled by each host its way.
- **Measured** (4 Dec, two Lambda instances; all of it in [TRAINING-LOG.md](TRAINING-LOG.md), 4 Dec): `bench/wordings`, 22 families (11 requests in Spanish and English, 12 wordings each, written by a model that did not know the commands). Wordings 0 to 3 of each family (88 conversations) were used to tune; the other 176 were never read, only counted. On those 176, with a tool per capability (tree `1099e7a`): **4B 164 (93 %), 35B (Qwen3.6) 165 (94 %), Qwen4-35B-A3B 173 (98 %)**. With the commands as lines of the osyr tool (tree `6457765`) the 4B had 114 (65 %) and the 35B 161 (91 %). The owner's three phrases ("Quiero ver la nota del dentista.", "Muéstrame la nota del dentista.", "¿Me dejas ver la nota del dentista?") pass with the three models; with the commands as lines the 4B failed the three.
- **Open, the user's files with Notes installed:** seven older families of 10 conversations, with Notes / without: 4B 44 / 56, 35B 54 / 64, Qwen4 65 / 64. With Notes' tools on offer the 4B reads a named file with the shell (four of its failures have the right answer) and the 35B looks in the notes first. Four rewordings of the system prompt, tried with the 4B, did not mend it. The files commands are now tools of their own when applications are installed (`files_find`, `files_list`, `files_read`, `files_undo`; same commands, same questions and checks). **Measured on 5 Dec** (TRAINING-LOG.md, 5 Dec): with them the 4B has 58 / 56 (the cost is gone: `read-note` 2 → 10) and 237 of the 264 wordings; the Qwen4 61 / 67 and 260. Of the Qwen4's six, two are "note down" becoming a note (the family's check is out of date), two a search in English for a Spanish file that ran out of calls (`files find` now looks inside the files at once and its hint names the language; not measured), two not Notes' doing. The 4B's "Enséñame la lista" told the list instead of showing it in that run and showed it in a later one: to be counted again.
- **Security review of the branch** (5 Dec, a helper's reading and mine): a confirmation the model wrote is refused and only the hash of a pending token is kept; Notes follows no link (a note is a regular file, the trash and the versions real folders, a trash that is a link holds no notes); what Notes keeps for itself is hidden from the shell and the files commands; a note's text reaches the model fenced as data. Still open: titles are not fenced, `rewrite` and removing every part ask nothing, 30 versions, undo across conversations, applications run unboxed.
- **Tests:** `tests/falken_cases.py` (135 cases); `tests/vm-checks.sh` [falken] (the window in a real sway: it opens, shows the note, leaves the keyboard, closes); in the Falken repository, 82 tests.
- **Not verified:** nothing built or booted yet: the window in a real sway (does it open beside the chat, how it looks with the theme), and the time the first `osyr notes` command takes on a slow laptop (Python starts three times: osyr, the application and, for a view, the window).

## v0.33.0 published (24 Nov)

- **Published on 24 Nov** from the image of `33182da` (`DIRTY=no`): `osyr.img.xz`, `osyr-update.img.xz`, the signed manifest and `osyr.ova`, with the signed tag `v0.33.0` on that commit, pushed to GitHub. It carries everything marked "in v0.33.0" above. The version before it, v0.32.0 (`9ebee2b`), is kept in `build/prev-9ebee2b-*`.
- **What had been run on that image before publishing:** `make test-vm ONLY=system`, 19 of 19 (`build/test-system-1124c.log`), and the `.ova`'s disk booted in QEMU, BIOS and UEFI, 2 of 2. The whole `make test` had been run on the image of `12976d0` (234 of 238, above), not on this one.
- **The whole `make test` on the published image, after publishing:** started on 24 Nov at 22:50, ended on 25 Nov: **247 of 247** (`build/test-all-v0.33.0.log`), with `disk-eject`, `update-image-boots-b` and `vision-on-demand` passing this time. A first attempt was cut in the vm phase.
- **Changelog corrected on 25 Nov** (`3260da3`, website republished; the image and the tag are untouched): a single provider is the second model without `osyr ai second` (`ai.second()`), the assistant asks before the conversation leaves the computer, and `osyr ai second off` turns it off; ejecting a disk and suspending on low battery had never worked without a remembered password, so "they work again" was wrong. Both found by a review of the changelog commit.

## Xwayland for the box's X11 programs (4 Dec 2026)

- **Why:** The owner installed Blender in the box (Debian 4.3.2, no Wayland backend): `osyr app run blender` failed with "unable to open a display". Decided on 4 Dec: Xwayland in the image, connected to the box.
- **Image** (`configs/osyr_x86_64_defconfig`): `BR2_PACKAGE_XORG7` (switch of the X11 libraries; no Xorg server), `BR2_PACKAGE_WLROOTS_XWAYLAND` (selects `XWAYLAND`, `LIBXCB`, `XCB_UTIL_WM`), `BR2_PACKAGE_MESA3D_OPENGL_GLX` (a libGL, so that Xwayland has GLX for Blender) and `BR2_PACKAGE_XAPP_XKBCOMP` (Xwayland runs it at start). About 8 MB more (estimate). `XORG7` also turns on xlib/xcb in cairo and pango.
- **sway:** `xwayland enable` written out in `/etc/sway/config` (lazy: nothing runs until an X11 program asks). Rules by `app_id` need no twin.
- **Box:** `/tmp/.X11-unix` mounted when the box is made (made first if missing; wlroots makes it itself when sway starts, even in lazy mode) and `DISPLAY` passed. A box that exists cannot get the mount: `osyr box status` shows `x11: false` and `osyr box upgrade` makes it again from a `podman commit`, keeping the programs. `osyr app run` explains the three cases of an X11 error (no `DISPLAY`, old box, other).
- **Tests:** `tests/box_cases.py` (50 cases, with the upgrade and its failure); `tests/vm-checks.sh`: `xwayland-session`, `box-x11-mounted`, `xwayland-lazy`, `xwayland-starts-on-demand` (xkbcomp of the image reads the keyboard map), `box-x11-client` (the X11 opening exchange from the box, no package installed: the VM has no room for one).
- **Not verified:** nothing built or booted yet; the image, the real `podman commit` with `--userns=keep-id` and Blender itself are for the VM.

## Security review, phase 0 (4 and 5 Dec 2026) — in v0.37.0

The first release of a review of the whole tree, file by file (404 tracked files, each read by one of seven parts). What protects what is in `docs/SECURITY.md`; a finding is made public when its fix is released, so this section lists what was fixed, not what is still open.

- **Factory passwords.** `osyr-firstboot` does not end without a password of the person's own and locks root whichever way it goes; it counts as done only when `osyr-factory-check` (at every start, `lib/factorypw.py`, marker in `/run/osyr`) has seen root off the factory password. `osyr-install` refuses to copy a factory password. `osyr sys status` and the chat warn while one is in force. No PAM file accepts an empty password (`sudo`'s own included). Tests: `tests/factory_cases.py`, `[factory]`, `firstboot`.
- **The code updater** (root) writes nothing in `/home` and follows no link when it writes, backs up or undoes. The shell files live in `/usr/share/osyr/skel` and `osyr-skel-sync` brings the person's up to date at each session start, as the person. Tests: `tests/update_cases.py`, `[skel]`, `[update]`.
- **Administrator.** A command not approved as administrator runs in a session of its own with no terminal. `osyr sys sudo always|task|minutes` (`lib/security.py`, `/etc/osyr/security.conf`); `sudo`'s defaults written out; root's Python isolated and called by full path. Tests: `tests/security_cases.py`, `[sudo-ticket]`, `[sudo-path]`, `[python-isolated]`.
- **Protected places**: one list, `lib/zones.py`, for the classifier, the write tool, `osyr files` and the box. Tests: `tests/zones_cases.py`.
- **The classifier** (`lib/shellguard.py`, `docs/SHELL-DESIGN.md`): its own lexer; `cd` followed as bash does; whole-folder readers judged by what is under the folder; a reader passes only with options known to change nothing; a name or an address the person did not type asks; a repository's settings read as git reads them (every folder upwards, `commondir`, repositories inside, `git help`). After a second reading of the classifier (5 Dec): `test`, `[` and `printf` judged by their own rules, a word judged with its quotes removed, a line that only sets a variable asks, each wrapper with its own short list of options, listing options read as whole words, the control tools (`systemctl`, `loginctl`, `busctl`, `pactl`, `iwctl`…) pass only when every option is known, a folder named by a pattern counts like one named in full, `git diff`/`git grep` judged by every folder named, and for `web open` the chat asks about the address the command's own parser and `web.aim()` give. After a second look at those fixes by two more readers (5 Dec): every match of a pattern is looked at; a word that bash opens in a way the classifier does not follow asks (`{a..b}`, `[^x]`, `~-`, `~name`); a pattern asks among the words of a program that does not take a plain list of files, and where it could hand over a name that begins with `-`; a wrapper named by a path is the program; `env -i` asks; `grep -r` counts the files that links lead to, and a search with no folder the one it is in; the control tools ask with an unknown `--name=value`. Tests: `tests/shellguard_cases.py` (1,276 cases), `tests/turn_cases.py` (143), `[shell]`, `[guard]`.
- **The backup** (`lib/backup.py`) leaves out the single files of passwords too (a pattern that ends in `/` is a folder only for rsync). Tests: `tests/backup_cases.py` (45).
- **The chat**: keys from `/etc/osyr/inputrc`; a command of the model's that carries `--confirm` or `--elevated` is refused; a command that uses the box runs in a group of its own and is stopped whole at its time limit.
- **The box** (`lib/box.py`): hidden folders made first and the folders above them mounted onto themselves (layout 1, an older box is made again once); real folders only (`BOX_BAD_FOLDER`); names as words, no shell line; the remake builds the new box under another name and changes the names last, with `settle()` to tidy up after a command that died. Tests: `tests/box_cases.py` (100), `tests/boxchat_cases.py`, `[box]` with the real engine.
- **Small ones**: `osyr-idle` reads the lock time as a number; the problem report sends a closed list, shows it, asks and deletes its bundle; `busctl` gets its arguments after `--` (`lib/notify.py`, `net.py`, `ui.py`; `tests/notify_cases.py`); `osyr ui display` hands on only settings it builds (`tests/display_cases.py`); `/etc/network` is 755 (`board/osyr/permissions.txt` and a tmpfiles line for systems that update), with an image check that nothing of the system is open to every program.
- **On the server**: the two diagnostics receivers run under accounts of their own, from `/opt`, with no home and no network beyond the machine.
- **Updating from v0.36.0** is done by v0.36.0's own updater; the release note says what to look at first.
- **A whole image** (5 Dec). The language model, the speech model, the voices (`models/`) and the token of the problem reports (`local/`) are files that git does not keep, and `post-build.sh` only warns when they are missing. The first image of this phase was built from a second working tree that had none of them: it came out without the natural voices and with an empty token, and the full test caught it by its voice checks. The check `image-complete` (`[system]`, so in every boot test) now says what is missing. A second working tree needs those folders before it builds an image to publish.
- **How little room a system started from the image has** (5 Dec). The first whole image of this phase passed the install and update tests (39 of 39) and 333 of the 334 checks of the image in QEMU; the one that failed was `box-remake`. The image's file system is as large as its files, so with the voices in it the person is left about 820 MB (1.2 GB free, less the 5% kept for root). Debian and one small program take 300 of them, and what is left is the 500 MB below which nothing more is installed, by a hair (16 MB that night). Making the box again asks for the box's own size on top of those 500 MB. The system was right: it refused before stopping anything, and the box went on working. The test was not: it had only met images without their voices. While `[box]` runs, the file system now lends the person most of what it keeps for root (`tune2fs -m 1`, back to 5 at the end); the section prints the room it finds (`INFO box-room`) and tries the refusal on purpose (`box-remake-refused-without-room`). With the room of that night at its worst, the three remakes of the section took 173 MB and every check passed. On a USB stick the answer stays the box's own message: install on the disk first. Open: whether the image's file system should keep 1% for root and not 5% (286 MB more for a person who has not installed). In the same run, `cron-rule-osyr-only` was seen to read the rule files without sudo, which only root can read, so half of it passed without looking; it reads them as root now and fails if it read nothing.
- **Published as v0.37.0 on 5 Dec**: the image, the short update and the file-by-file list (57 new objects, 22 MB: what an installed laptop downloads), and the same morning the VirtualBox file, booted in QEMU in BIOS and UEFI before (the one on the website had stayed at v0.35.0). What it rests on: the 23 native test files; the install and update tests (39 of 39) and the image in QEMU (333 of 334, the one being the test's room as said above) on the image of 7055d49; and the sections `system`, `voices`, `piper`, `guard`, `box` and `sudo-path` (127 of 127) on the published image, 2acf23f, whose files are the same but for `build-info`. The whole test of the published image itself is the nightly one. Not tried: an update from v0.36.0 on an installed disk (the test updates an image to itself).
- **The plan is public** (5 Dec). `docs/SECURITY-PLAN.md` is the plan of 4 Dec whole, as the outside review wrote it, under a short note that says so. The owner decided it on 5 Dec ("the project is open source"), in place of the earlier answer to its question D22: it names what is not fixed yet (phases 1 to 5, F and S). The findings of the file-by-file review that are not fixed stay unpublished, as the top of this section says.

## v0.38.0 (in progress)

- **Number addresses in network commands** (`lib/shellguard.py`): a number address passes without a question only when it is this computer, a home address, one of the two known name servers or one the person typed; a name server given by number is judged the same way; odd spellings ask; `ping` has ceilings. Tests: `tests/shellguard_cases.py`.
- **No automatic login without encryption** (5 Dec 2026, plan 3.3, decision "a password now, users later"). `getty@tty1` runs `/usr/lib/osyr/osyr-getty`, which decides from `/etc/osyr/install.conf` and `/etc/fstab`: the stick logs in every time; an installed disk with `ENCRYPTED=no` always asks the password; with `ENCRYPTED=yes` the first login is automatic and sets `/run/osyr/autologin-done`, so the next one asks. The installer says so before installing; `osyr update image` already carries `install.conf`, and a test checks the choice survives. Tests: `tests/image_cases.py` (`login_cases`), `tests/factory_cases.py`, and for the booted system `[login]` in `tests/vm-checks.sh` and `install-*` in `tests/run.py` (not run yet: no image could be built). **Several users is a planned feature**, after the server and signing-key work; today `osyr` is named in a few places (listed in the work log) and the login user is one variable in `osyr-getty`.

## v0.40.0 (published 6 Dec 2026) — the interface frozen for training

- **What it brings**: the changelog's entry (web/changelog.html). The security items closed are in
  `docs/SECURITY.md` (sections 1, 6, 11 and 12); the review's follow-up list is private.
- **Tested before publishing**: the native tests; in QEMU the sections system, login, desktop, names (with
  `bar-survives-redraws`), bluetooth, image-signer, update (with `update-address-https-only`), drive, falken,
  files, browser, idle, hwtest, shell, guard and skel: 165 of 165. Not run: the install and image-update tests
  (the nightly test).
- **The change of signing key starts here**: `update-signers` lists the old key, the new one (kept off the build
  server) and its spare. The next version is signed with the new key and withdraws the old one.
- **Frozen**: the owner decided on 5 Dec that the interface the model is trained on is v0.40.0's
  (`docs/TRAINING-READINESS.md`). A change to the tools, the command list, the prompt or the confirmations
  after this forces a new baseline.
- **Found after publishing**: "undo that" after a change made in a conversation's first turn found nothing
  (`aa25721`, for the next version).

## v0.41.0 (published 6 Dec 2026)

- **"Undo that" after a change made in a conversation's first turn** (`aa25721`): the conversation is named at its
  first question, before any tool runs.
- **The next applications are planned** ([APPS-PLAN.md](APPS-PLAN.md), 6 Dec): Agenda, then Music and
  Photos, then Mail, each published when it is ready and measured.
- **Agenda, the second Falken application** (6 Dec; Falken `5a45577`): appointments in `~/Calendar/agenda.ics`,
  days and times in words (English, Spanish, French, German), repeating ones, one day of a series changed or taken
  out, notices before, undo, a day or week view. Its notices are told by `osyr remind agenda`, a minute timer
  started on entering the session (on screen and spoken; one missed while the computer was off is told once, as
  missed, if the appointment is still ahead). Tests: 24 in Falken, `tests/agenda_cases.py` (19), and the
  benchmark's `agenda` checks (`tests/bench_cases.py`). Not yet measured with a model.
- **The new release key signs** (v0.41.0, the owner's choice of 6 Dec): the tag and the manifest are signed on his
  computer (`scripts/sign-release.sh`); `scripts/publish.sh img` and `scripts/renew-manifest.sh` write the
  manifest unsigned, print his command, and publish when the signatures are back and good. The old key is out of
  `update-signers` and in `update-revoked`. Published 6 Dec (QEMU: 69 of 69 in system, login, desktop, idle,
  falken, drive, browser and update); the old private key is deleted from the build server.
- **One tool per application** (`OSYR_APP_TOOLS=one`, off by default): the applications' capabilities as one tool
  each, with the capability as its action ([ARCHITECTURE.md](ARCHITECTURE.md)). Tests: 15 cases in
  `tests/falken_cases.py`; the benchmark counts its calls as the capability's own (`tests/bench_cases.py`).
- **Only the applications the chat needs, the default** (7 Dec, the owner's choice after run ab1): `OSYR_APP_TOOLS`
  unset is now `named` (A); `each` keeps the old way, `choose` (B) is an option. The 4B passed 393 of 520
  conversations this way against 332 with every tool given; the Qwen4 the same in every form. Benchmark runs that
  compare with older ones must set `OSYR_APP_TOOLS=each`. Tests: `tests/agenda_cases.py` (the default and both forms).
- **A test brought up to date**: `tests/sandbox_cases.py` repeats a first Bluetooth pairing with the person's yes
  (`--confirm`), as the chat does since v0.40.0; three of its cases failed after that change.
- **The training pilot** (5–6 Dec, [TRAINING-LOG.md](TRAINING-LOG.md)): the fine-tuned 4B does not pass its gate
  (nothing gained on new kinds of task); training is paused until there are about twice as many (the owner's decision). It
  changes nothing in the image.

- **Slides, the first office application** (7 Dec, [OFFICE-PLAN.md](OFFICE-PLAN.md); Falken `c6a5dac`, branch
  `slides`): presentations as `.odp` in `~/Documents`, written with the standard library and opened by real
  LibreOffice (PDF and PPTX) in a container; title slide, title and points on two levels, notes, a photo from
  `~/Pictures`, three looks; text that does not fit is refused with how much to cut; `.pptx` and foreign `.odp` read
  cleaned, never changed (`new` with `from` copies). PDF and PowerPoint through `osyr box convert` (from the
  Documents branch since the integration below). Tests: 30 in Falken, `tests/slides_cases.py` (15),
  `tests/bench_cases.py` (the `slides`/`slide` checks), and three wordings families in es and en (72
  conversations). Not yet measured with a model.
- **Review fixes** (7 Dec, branch `worktree-agent-a18e2781302dd10b2`): `look` never connects to the vision socket;
  an agenda appointment's reminder (`notice`) is asked about after outside content; `osyr net firewall` reads
  verdicts past comments and jumps; a refused request after tool results is kept and saved. Merged.
- **Mail** (7 Dec, [MAIL-PLAN.md](MAIL-PLAN.md); Falken branch `mail`): one IMAP/SMTP account set up by the person
  (`osyr mail account`), a Maildir copy, cleaned text, sending only to known addresses and always asked; the chat
  gives the applications the person's own words (`FALKEN_TYPED`); `setup.mail` and six Mail and eight injection
  families in the benchmark; `tests/mail_cases.py`. Merged; not yet measured with a model.
- **Documents** (7 Dec, [OFFICE-PLAN.md](OFFICE-PLAN.md); Falken branch `documents`): letters and reports as
  `.odt`, versions and undo, foreign `.docx/.odt/.pdf/.doc` read clean; `osyr box convert FILE --to FMT [--out
  PATH] [--json]` (LibreOffice in a one-off container: no network, a copy of the file, macros off; `--install`
  once, about 300 MB); `setup.documents`, eight wordings families; `tests/documents_cases.py`. Merged; not yet
  measured with a model.
- **Sheets** (7 Dec, OFFICE-PLAN; Falken branch `sheets`): `.ods` written and read with the standard library,
  formulas computed, real ODF charts, CSV here and PDF/Excel through the box; `setup.sheets`, seven wordings
  families; `tests/sheets_cases.py`. Merged; not yet measured with a model.
- **Office integration** (7 Dec): the four branches merged in OSYR and Falken (`integrate` in both). One converter
  interface: Documents, Sheets and Slides all call `$FALKEN_CONVERT` (a JSON command; default `osyr box convert`),
  which accepts pdf, odt, ods, odp, docx, xlsx, pptx, csv and txt (Slides reads `.ppt` through `--to odp`). The
  benchmark photographs office files once (`OFFICE`, base64, up to 4 MB) and `bench/verify.py` has one ODF reader
  (`odf_read`) for the document, sheet and slide checks; `tests/bench_cases.py` now also runs the `documents`
  checks, which no branch called.
- **The problem report and the applications** (7 Dec, the owner's decision): `osyr-diag` adds `apps/` (`lib/osyr/osyr-diag-apps`,
  code in `osyr/appsdiag.py`). It gives Falken's version and, for each application found from its manifest, whether it
  starts (each started on its own, with a time limit) and its capability count. It adds counts of notes, events,
  songs, playlists, photos, albums and office files, and yes/no checks: mail account, browser socket folder, and
  `osyr box convert` with its LibreOffice image. It never sends content. The chat writes `apps.log` (time,
  application, capability, code, seconds, and where a crash happened, without its message), which is in
  `SENT_LOGS`. From the Falken host's `audit.jsonl` only fixed fields are read. Screenshots: "Take a screenshot of
  the screen now?" (`--shot-now`, `/report screen`; a sway terminal steps aside to the scratchpad, otherwise a
  3-second countdown). From a terminal that is a sway window the report goes desktop by desktop (20 Dec,
  `osyr/diagdesks.py`): it moves to each workspace with windows, asks yes/no for it, and comes back; `memory-by-program.txt`
  (`osyr/diagmem.py`) lists the programs by memory; `apps/browser-bar.txt` carries the tab bar's fixed log lines. The last 3 screenshots are picked by number, at most 4 MB each and 12 MB in all. Tests:
  `tests/diag_cases.py` plants canaries in notes, the agenda, music, photos, mail, the browser, the host log and
  apps.log, and checks the counts, the picture taken now with a stand-in for grim, and the choice by number.
- **Diagrams** (8 Dec, [APPS-PLAN.md](APPS-PLAN.md); Falken branch `diagrams`): flowcharts, org charts, mind maps,
  sequence diagrams, networks and timelines as `.drawio` in `~/Documents`, made from a short description the model
  writes and laid out here (layered, tidy trees, radial, lifelines); changes go back to the description kept in the
  file, or are made in place when the file was edited in draw.io; PNG, SVG and PDF with no other program (DejaVu
  outlines; the PDF through the shared `falken.pdf` since the office-render merge). Infrastructure, C4 and UML kinds
  added the same day, with draw.io's own stencils (names checked against its sources). Tests: 65 in Falken,
  `tests/diagrams_cases.py` (18), `tests/bench_cases.py` (the `diagram` checks, with `kind`, `group` and `shape`),
  `tests/falken_cases.py` (ten applications), and thirty-six wordings families in es and en (432 conversations).
  Not yet measured with a model.

## The office draws for itself (8 Dec 2026)

- **Chosen by the owner** (8 Dec): OSYR shows its own presentations and charts and makes their PDFs without LibreOffice;
  PowerPoint, Excel and Word copies may still need it in the box. Falken branch `office-render`, OSYR branch
  `office-render` (not merged).
- **Built**: `falken.ttf`, `falken.draw`, `falken.pdf` (standard library only; [OFFICE-PLAN.md](OFFICE-PLAN.md) 2.3
  and 2.4). A sheet's chart goes on a slide as the picture `sheets://<sheet>/chart` (what a model already wrote, and
  got NOT_FOUND): SVG and PNG in the `.odp`, LibreOffice and PowerPoint show it, the numbers kept in
  `Charts/<key>.json`. `slides show` shows the slides as they look (paged view: PgDn/PgUp); `slides export pdf` and
  `sheets export pdf` (tables and charts) are drawn here. Each step writes Falken's `office.log`, read field by
  field into the report's `apps/office-steps.txt` ([TRACES.md](TRACES.md)).
- **Tests**: Falken `tests/test_office_render.py` (font, drawing, an independent PDF structure reader, charts on
  slides, a forged chart, the paged view) and the slides and sheets suites; OSYR `office_cases` in
  `tests/falken_cases.py`, `traces-office` in `tests/diag_cases.py`, and three bench requests in both languages
  (`slides-show`, `slides-chart`, `sheets-pdf`; `slides <name> has chart` in `bench/verify.py`).
- **Independent review** (8 Dec), five problems and one minor, all fixed with a test each: lines broke in cubic
  time (a 1,500-character point took 18 s; now milliseconds, and a slide read from a file is cut before it is
  drawn); a PNG could unpack without limit (now to the size its header says); a sheet's PDF and charts had no
  ceiling (now only filled cells are laid out, 50,000 cells or 300 pages at most, `TOO_BIG` past them; charts
  average to 200 points); a chart on a slide lost its points after 200 without a word (now averaged, and said);
  16-bit, interlaced and big transparent PNGs became grey boxes in the PDF (now carried; one that still cannot be
  goes to LibreOffice, or is named). The chart cache keeps 64 pictures; axis labels are a bit larger.
- **Image**: about 0.2 MB more (66 KB of new Python, its compiled copies, and the changes; no new package: DejaVu,
  poppler and Python were already there). It changes
  what the image does, so it goes out in v0.45.0.

## The USB stick's room: the root takes the whole device (8 Dec 2026)

- **Found** in the night test (8 Dec): the box had 442 MB free, under its 500 MB minimum (`BOX_DISK_FULL`).
  Booted from the stick or the OVA, the home folder (and the box) is inside the root, partition 2 of `osyr.img`
  (7 GiB, fixed in genimage), and nothing grew it: the rest of a 32 or 64 GB stick was never used, and the OVA's
  disk was the image's 7.3 GB. Only `osyr-install` (its own `/home` partition) and `osyr update image` (its slot,
  `resize2fs`) used the room.
- **Now**: `osyr-growroot.service` (`osyr/growroot.py`, enabled by a drop-in of `multi-user.target`, so a code update
  brings it too) grows partition 2 to the end of the device at every start, before the login, and then its ext4
  online. Only on the image's own layout (MBR id `0xa105a105`, ESP then root, two partitions) and never with
  `install.conf`; never shrinks, at most 2 TiB (MBR), ends on a MiB; each step looks at what is there, so a start
  cut short is finished by the next. One line in the journal says what it did or why not. A fake-capacity stick (reports 64 GB, holds 8, wraps past its end) is
  not grown: before the table it reads, with O_DIRECT and never writing, 4 KiB at 8, 16, 32 GiB... and stops if
  any equals sector 0 (or a read fails). The `.ova`'s disk is now
  32 GiB (dynamic VDI: the host keeps only what is written). The image and the `.img.xz` are the same size.
- **Tests**: `tests/growroot_cases.py` (the plan on tables as sfdisk gives them, the table written by the real
  sfdisk into a sparse file, the unit); `[system] disk-grown` in the VM, whose disk is now a 16 GiB qcow2 over the
  image (`VM_DISK_GIB` in `tests/run.py`; the image is still never written). Tried by hand on the VPS: a loop device
  with the image's layout, ext4 mounted, grown 0.5 to 1.9 GiB online, second run nothing to do.


## Photo editing by asking (8 Dec 2026) — for v0.45.0

- **Asked by the owner** (8 Dec): edit photos by asking the assistant, no mouse editor. Photos (Falken `8755b01`,
  `46eb588`, `cd0d387`, branch `photo-edit`) gains `edit` and `compare`: crop (halves, thirds, corners, centre,
  tighter, without a side, square, 16:9...), rotate and straighten, flip, light, contrast, saturation ("less dark"),
  auto-improve, black and white, sepia, blur a part, a caption, smaller for mail or WhatsApp (pixels, KB, half),
  JPEG/PNG/WebP, remove the location; several at once. The photo is never written: the copy is
  `<name>-edited.<ext>` beside it, made again from the photo with every edit, and undo goes back one edit at a time
  to no copy. Exif is kept (GPS too unless asked), the orientation applied; no Exif thumbnail or maker's notes.
  `compare` shows before and after in Photos' window. Not done: anything around a face, red-eye (no face finder).
- **Pillow in the image** (`BR2_PACKAGE_PYTHON_PILLOW`, with the JPEG, WebP, FreeType and zlib the image already
  has): about 2.4 MB, 0.7 MB in the download. A package: MINOR, v0.45.0. Not built yet in Buildroot here (the shared
  build tree was left alone); the first image build is its test.
- **Trace**: `falken/photos.log`, read by `appsdiag.photo_edits()` into `apps/photo-edits.txt`; `summary.txt`
  counts photos with edits and names the engine (docs/TRACES.md).
- **Tests**: Falken `tests/test_photo_edit.py` (18); `tests/photos_cases.py`, `tests/falken_cases.py` (the chat's
  `photos_edit`, `photos_compare`, `photos_undo`); `tests/bench_cases.py` runs each family's ask through the real
  application. Sixteen wordings families `photos-edit-*` (8 requests, es and en), not yet run on a model.

## Passwords: the person's vault (8 Dec 2026)

- **Asked by the owner** (8 Dec), security-critical: a password manager for OSYR and Falken where the assistant never
  sees, reads, speaks, logs or sends a password. OSYR branch `passwords`, Falken branch `passwords` (`d4f6d92`,
  `browser.autofill`); neither merged.
- **Built**: see [PASSWORDS-PLAN.md](PASSWORDS-PLAN.md).
  - The vault is an age file (scrypt and ChaCha20-Poly1305 on OpenSSL's libcrypto, no new package).
  - `osyr passwords unlock|lock|status|list|add|generate|show|copy|delete|fill|import|export|change-master`.
  - `osyr-vault` holds the key only while unlocked and is not dumpable. It locks after 10 minutes without use,
    with the screen lock, and before sleep (`osyr-idle sleep-lock`).
  - Autofill: Super+P or `browser.autofill`. It fills only on the exact origin, in the main frame, after a
    random letter pressed in the vault's own window (`falken-passwords`).
  - Import from CSV, KeePass KDBX 4 and age. Export to KDBX 4 or age, and to plain CSV only with `--plain`.
  - osyr-chat lets the assistant run only `list|status|lock|generate|fill|delete`. The clipboard tool refuses a
    copy marked `x-kde-passwordManagerHint`, and `osyr app type` types nothing while the vault's window is up.
  - New commands: MINOR at the next release.
- **Review fixes** (8 Dec, independent review): `look`, `osyr ai look` and `osyr ui screenshot` refuse while a
  password may be on the screen (`show`, the vault's window, a page showing a filled one: `onscreen.py`); every
  copy a page makes of a filled password is `[hidden]` in the reader's and the link's answers; the chat runs
  `passwords` commands without its terminal; the link is checked by `/proc/PID/exe`, exact arguments and
  `link.pid`; hosts IDNA 2003 would change get no origin, and imports take it from the address only; every
  command is hardened; OpenSSL output goes straight into bytearrays; the clipboard tool reads state and text in
  one `wl-paste --watch` call, and the shell does not run `wl-paste`, `xclip` or `grim`. The fixed prompt grows
  by 27 tokens with the browser's instructions in it (5,843 → 5,870 with every application, 4B tokenizer), 0
  without applications. Box programs reaching the Wayland socket stay a stated limit (sway's security context is
  possible, not applied).
- **Second review** (9 Dec): `show` wipes the screen on SIGTERM/SIGHUP and ignores Ctrl+C; the fill is noted
  (vault `filled`, link) before the page gets it; look refuses while any tab is on a filled site (link
  `exposed`, fails closed); pages of a filled site carry `vault_filled` and a remote model gets them only after a
  yes; the plain-copy limit is stated.
- **Third check** (9 Dec): one rule in one place: after any fill in the session, every browser result carries
  `vault_filled` (agent core `run_app`, from the vault's `filled`), and a remote model gets it only after a yes;
  the link reads `filled` at start; new person-only `osyr passwords forget-fills`.
- **Fourth check** (9 Dec): a result is marked whenever its call reached the browser, nested ones too (the
  Falken host counts browser calls in `browser-reached`; news.open); after a fill, look refuses while the browser
  has any tab.
- **Trace**: `~/.local/state/osyr/passwords.log` (fixed words only; never sent by the report).
- **Tests**:
  - `tests/passwords_cases.py` (228): RFC vectors, an age reader and writer made apart with `cryptography`, the
    daemon, the terminal-only commands on a pty, an end-to-end fill through Falken's real link and the stand-in
    page, and test secrets searched for in every state file and in an `osyr-diag --local` bundle.
  - `tests/passwords_kdbx_cases.py`: KeePass, against an encoder and decoder made apart.
  - Falken `tests/test_browser.py` (four new tests).
  - Eight bench families `passwords-*` (es and en), not yet run on a model.
- **Left for a laptop**: the window under sway, `reader.js` in a real WebKit (there is no JS engine on the build
  machine), the locks, the clipboard, `age -d` and KeePassXC interop (PASSWORDS-PLAN, last section).

## News (8 Dec 2026) — for v0.46.0

- **Asked by the owner** (8 Dec): the news from the sources each person chooses, as a short spoken briefing, with a daily
  briefing ("el parte", 07:30 the suggested time) and alerts on a topic; a section "Tecnología e IA" on by default;
  nothing about Spain hard-wired. Falken branch `news` (`7f91013`, `8dc5670`, `ca0192f` after the review), OSYR branch `news` (not merged).
- **Built**: see [APPS-PLAN.md](APPS-PLAN.md), "News". 142 feeds in the catalogue (a data file), all fetched live on
  8 Dec 2026; the first use proposes a set from the locale and asks. The minute timer of the Agenda's reminders
  (`osyr remind agenda`) runs News' `tick`: the daily briefing prepared at its time or at the next start or wake the
  same day, one notice that stays until closed, never spoken unasked; `osyr-chat` shows it at once when it opens;
  "léemelo" reads that turn's answer aloud (`read_aloud`). A new application: MINOR, v0.46.0.
- **Trace**: `falken/news.log`, rebuilt by `appsdiag.news_steps()` into `apps/news-steps.txt` (docs/TRACES.md).
- **Tests**: Falken `tests/test_news.py` (34, with `tests/news_fake.py`: no network); `tests/news_cases.py` (32),
  `tests/falken_cases.py` (eleven applications), `tests/bench_cases.py` (the `news` checks: the right action passes
  each family, a wrong one fails). Twenty-six wordings families `news-*` (13 requests, es and en, `setup.news` with
  the stand-in sites), not yet run on a model.

## The camera: photos (8 Dec 2026) — branch `cam`, not merged, image not built

- **Asked by the owner** (8 Dec): photos with the webcam ("hazme una foto") and video calls in the browser. Plan and
  reasons: [CAMERA-PLAN.md](CAMERA-PLAN.md); rules: [SECURITY.md](SECURITY.md) 11b.
- **Calls in the browser: not now** (coordinator's decision after the independent review of 8 Dec, until the owner says
  otherwise): WPE's sandbox has no network for WebRTC (only loopback candidates), WebRTC would let any page read the
  LAN and IPv6 addresses, the permission question could be spoofed or answered by a held key or a virtual keyboard,
  and fullscreen hides the bar. A first version (WebRTC, a cog patch, a per-site question, Falken permissions) was
  removed; WPE stays without MediaStream and WebRTC. Calls: SIP (branch `voip`) or a program in a box.
- **Built**: `osyr camera photo|status` (`osyr/camera.py`; asks every time, never "always"; the camera is opened only
  after the bar acknowledges it drew `● CAM photo` and its notice; `~/Pictures/Camera`); the bar's `● CAM` from
  inotify on every `/dev/video*`, every open beyond the photo's own shown; a notice on mako's overlay layer while a
  camera is open (above fullscreen). No package added: 0 MB. Trace: `camera photo`, `camera capture` (size only).
- **Tests**: `tests/camera_cases.py` (39). Families `camera-photo`, `camera-status` (es, en; 12 wordings each), not
  yet run on a model. Version when released: MINOR (new commands).
- **Needs the laptop** (CAMERA-PLAN 4), each step with the owner's OK before the camera is turned on.

## Calls over SIP (8 Dec 2026) — branch `voip`, not merged

- **Asked by the owner** (8 Dec): free calls between SIP accounts, and calls to ordinary phones when the person sets up
  their own SIP provider with credit.
- **Built**: baresip 4.13.0 and libre 4.13.0 as packages of their own (`package/baresip`, `package/libre`; not in
  Buildroot 2026.08.1), with only the modules used (PipeWire, Opus, G.711, SRTP, STUN/ICE/TURN, the menu and the JSON
  control); OSYR's patch makes the control a Unix socket (`ctrl_tcp_listen unix:/path`, mode 0600), built and tried
  on the build server on 8 Dec. `osyr call` (`osyr/call/`: accounts, a call, answer, hangup, mute, hold, dtmf,
  status, history) and `osyr-calld` (`osyr-call.service`, a user service, only with an account) that runs baresip,
  turns its events into state (the bar's ● EN LLAMADA), notices, a ring tone, the person's history and traces,
  and starts the echo canceller (`call-echo-cancel.conf`) only while a call uses the microphone. Talk mode pauses
  during a call and comes back after it; "contesta"/"cuelga" answer or refuse a ringing call in talk mode without
  the model; Super+Alt+A and Super+Alt+H. Contacts: the Falken Contacts application when it is installed, else
  vCards in `~/Contacts` (`osyr/call/contacts.py`, a small adapter). Security in docs/SECURITY.md ("Calls", 9 and
  10b). A new command and packages: MINOR.
- **Size**: about 2.1 MB uncompressed on the image (libre 0.85 MB, libbaresip 0.45 MB and its 13 modules about
  0.35 MB, measured stripped on the build server without Opus and PipeWire; libopus about 0.35 MB; the Python and
  configuration about 70 KB); the ring tones are made at run time.
- **Independent review (8 Dec), fixed the same day**: the chat reads `osyr call` lines with the command's own
  parser (an option's value was taken for the action: `call --account x account remove casa` ran unasked); sip:
  addresses that are numbers count as paid whatever the host (percent-decoded, service codes, `user=phone`, IPs);
  the service checks the person's yes itself; `dtmf` asks with the keys (more than 3, or after outside content);
  the caller's own display name never reaches the model; a baresip crash exits 1 (systemd restarts it); calls
  hung up while being set up, or unknown to the service, are ended; no listening TLS socket (`filter_registrar`;
  127.0.0.1 is not possible, the provider could not be reached); talk mode lets the microphone go at once on dial
  or answer, drops what it heard during a call, and answers by voice only when nothing else plays; `--stun` and
  the account line refuse `;` and `=`; `host-pkgconf` and the LICENSE hashes. The tool's line is now 41 tokens with
  the 4B's tokenizer (was 67).
- **Tests**: `tests/call_cases.py` (169: a fake baresip speaking its control protocol; the questions, the tokens,
  the files' modes, the history, that the traces carry no number, the bench setups), `tests/call_baresip_real.py`
  (against a real baresip built with OSYR's patch, `OSYR_TEST_BARESIP`: an untrusted certificate is refused before
  anything is sent, REGISTER and INVITE go over TLS, the audio offer is RTP/SAVP only, nothing listens on TCP;
  also tried on 8 Dec against a public registrar, which answered 403 to a made-up account), `tests/voice_cases.py`
  (talk pauses for a call, also at the call's signal, and comes back). Ten wordings families `call-*` (contact, number, answer, hangup, ambiguous;
  es and en, twelve wordings each), not yet run on a model.
- **To check on real hardware with a real SIP account**: the image build (the two packages, the Opus and PipeWire
  modules), registration over TLS and its keep-alive behind a home router (an incoming call after 30 minutes idle),
  audio both ways through the firewall (the provider's media must accept the laptop's first packets: symmetric
  RTP), SRTP negotiation with the provider (`srtp-mand` may be refused by some; SDES only), the echo canceller in a
  call on the laptop's own speaker, the ring tone's volume, DTMF in a provider's menu, and the dial format of the
  provider for phone numbers (`sip:+34...@server`).

## Weather and Maps (8 Dec 2026) — branch `weather`, not merged

- **Asked by the owner** (8 Dec, approved): the weather ("¿lloverá mañana?", "tiempo esta semana en Madrid", "¿qué
  temperatura hace?") and maps ("¿dónde está...?", "¿cómo llego de A a B?"). Falken branch `weather` (from
  `notes-secretary`), OSYR branch `weather` (from `main`); neither merged nor pushed. A new feature: MINOR when released.
- **Weather** (Falken `apps/weather/`; capabilities `now`, `forecast`, `set_home`, `home`, `morning`): Open-Meteo, free
  and keyless (non-commercial use, under 10,000 requests a day). The home place is set once by name through Open-Meteo's
  geocoding; no IP geolocation (not built: nothing is looked up unless the person names a place). Units follow the
  locale (Fahrenheit, mph, inches for `US`; mph for `GB`; Celsius, km/h, mm elsewhere). Forecasts are cached 30
  minutes, geocoding a day. `weather.morning` puts one line of today's weather at the top of the news briefing: News'
  `brief` (when no topic is asked) and the briefing its 7:30 tick prepares (`ready.json`, shown by `ready_note`) call
  `weather_core.morning_line()`, which never raises (a service that does not answer leaves the news as they were).
- **Maps** (Falken `apps/maps/`; `lookup`, `open`, `route`, `set_home`; named so that `find` and `show` stay the names
  of the user's own data in the system prompt): Nominatim for places (User-Agent `OSYR/1`, at most 1 request a second
  across processes by a lock file, answers cached a day) and the FOSSGIS OSRM servers `routing.openstreetmap.de/routed-foot|bike|car`
  for distance and time (the project's `router.project-osrm.org` serves only the car profile; FOSSGIS' is free with fair
  use). `open` goes through the browser with the address rule (`falken/address`; openstreetmap.org); the route link is
  `openstreetmap.org/directions?engine=fossgis_osrm_*`. The home address is kept as text, looked up only for a route
  from or to home; it is never sent otherwise.
- **Shared**: `weather_net.py` (the fetch is News' `news_net.fetch`, now taking a User-Agent and Accept; one JSON answer,
  the state folder, the locale, the rate rule, the trace). Traces `weather.log` and `maps.log` (codes and timings only;
  `appsdiag.places_steps()` rebuilds them into `apps/weather-steps.txt` and `apps/maps-steps.txt`; docs/TRACES.md).
- **Tests**: Falken `tests/test_weather_maps.py` (24: no home and no look-up, home by name and country, rain verdicts,
  week and date, units by locale, the 30-minute cache, coordinates rounded, a service down, the trace holds no place,
  the morning line and the briefing, Nominatim's headers, cache and one-request-a-second, routes by mode with links, no
  route, miles, the home address sent only when asked, `open` and its address flag), all with the fake HTTP server
  `tests/news_fake.py` (no network). OSYR: `tests/bench_cases.py` `places` (the right action passes each family's state,
  a wrong one fails it), `tests/falken_cases.py` (thirteen applications). Twenty-two wordings families (`weather-*`: rain,
  week, now, sethome, morning, nohome; `maps-*`: where, walk, car, bike, private; es and en, 12 wordings each),
  `setup.weather` / `setup.maps` in the driver and `weather ...`, `places ...` checks in `verify.py`, not yet run on a model.
- **After an independent review (8 Dec)**: every call has an overall deadline (Weather 12 s, Maps 20 s) carried through
  each fetch, the rate wait and its lock; the name look-up, which has no limit of its own, runs in a thread that is
  left behind. The weather line of the news briefing runs in parallel with the feeds, is cut after 5 s, and a prepared
  briefing's own line is reused. Weekday names and "weekend" (es and en) are accepted; the locale and time zone are News'
  (`news_net.locale()`, `/etc/localtime` counts) and the line speaks the language of the news settings; GB distances in
  miles; Maps opens only https on www.openstreetmap.org; odd answers (non-list results, None values) are skipped;
  the traces are in `NEVER_SENT_LOGS` of `osyr-diag`. Prompt cost (characters, the `one` form of the tools):
  +5,122 before the cut, +3,430 after, against v0.46.0's 61,693 (the `each` form: +5,625 and +4,265); not measured in
  tokens (the tokenizer of the running server needs its key).
- **Not done**: IP geolocation (only if the person asks; no service chosen), a map picture inside OSYR, routes with
  steps (only distance and time), alerts of rain. The image was not built.

## Contacts (8 Dec 2026) — for v0.47.0

The owner approved it (8 Dec). Falken branch `contacts` (from `notes-secretary`), OSYR branch `contacts` (from `main`): neither
merged nor pushed.

- **Built**: see [APPS-PLAN.md](APPS-PLAN.md), "Contacts". `~/Contacts/contacts.vcf`; add, find, get, show, list,
  change, delete (asks), merge (asks), duplicates, import (vCard 2.1/3.0/4.0), export; undo by version. Two people that
  fit a name are never chosen between (`AMBIGUOUS`). **Mail**: one person with two addresses is asked about ("which
  address"), the unknown-name answer points to `contacts.add`. **Agenda**: new `birthdays` (yearly all-day events from
  the contacts, idempotent, one person or everyone). A new application: MINOR, v0.47.0 (not released).
- **Trace**: `falken/contacts.log`, rebuilt by `appsdiag.contacts_steps()` into `apps/contacts-steps.txt`
  (docs/TRACES.md); the report's summary counts the contacts.
- **Tests**: Falken `tests/test_contacts.py` (29), `tests/test_agenda.py` (+5, `birthdays`), `tests/test_mail.py` (+1);
  `tests/contacts_cases.py` (23), `tests/falken_cases.py` (twelve applications), `tests/bench_cases.py` (the `contacts`
  checks: the right action passes each family, a wrong one fails). Ten wordings families `contacts-*` (add, find, mail
  to a contact, ambiguous name, vCard import; es and en; `setup.contacts`), not yet run on a model.
- **After an independent review (8 Dec)**: a result over 16 MB is refused (`TOO_BIG`) and kept versions are read whatever
  their size, all of them together capped at 200 MB; photos keep `ENCODING=b`, 8-bit files are read by the line's charset or
  Windows-1252, `itemN.` groups survive and are renumbered in a merge; an import builds its indexes once (2,000 cards
  in about a second, was quadratic) and leaves out a card over 200 KB; a person is chosen automatically only from their
  name (a word in an email, address or note answers `AMBIGUOUS`; words match from their start); `agenda.birthdays`
  prefers the exact name and takes an id or UID; Mail says "more than one address" only for one card and "several
  people" otherwise; the prompt note of the application is gone and its description is 130 characters.
- **Prompt cost** (Qwen3.5-4B tokenizer, llama.cpp b8117 `/apply-template` + `/tokenize`, system prompt and tools, `main`
  against branch `contacts`): the default form (`named`) 5,857 to 5,964 tokens (+107: `use_contacts`), every tool
  (`OSYR_APP_TOOLS=each`, 131 to 145 tools) 21,570 to 23,548 (+1,978: Contacts' tools and `agenda_birthdays`).
- **Not verified yet**: the families on the 4B and the Qwen4, a real phone's export, the window (`contacts.show`) on a
  screen, the image (not built).

## The owner's report of 8 Dec 2026 (v0.44.0, apps part) — fixes for v0.45.0

- **What it showed**: the morning's calls ran on v0.43.0 (v0.44.0 was installed at the 12:10 boot). Mail's four
  `APP_ERROR` (36 s, "did not answer in time") were the big first mailbox that v0.44.0 already bounds: its first call
  answered in 16 s and the copy in the background finished (609 s, `complete=yes`). `NO_ACCOUNT` x2 were on 7 Dec,
  before the account was set. Sheets' `NOT_CONVERTED` and Slides' `CONVERT_NOT_INSTALLED` (PDF) were v0.43.0
  needing LibreOffice; v0.45.0 draws both PDFs itself (checked on the same case: a two-word sheet with a bar chart,
  and a deck made by `slides.new` with that chart).
- **Slides' `NOT_FOUND`**: the model wrote the chart as `![](sheets://Valores%20mensuales/chart)`, as a link writes a
  space. Falken `28a48b1`: a picture's name that names nothing as it is is tried once more with its %-escapes read.
  Bench families `slides-chart-new-es`/`-en` (a new deck with a two-word sheet's chart).
- **`sheets.new` slowest 4199 s**: apps.log counted the whole call, and the chat's own steps around the program
  (questions to the person) with it, so where the 70 minutes went cannot be told from the report (the program itself
  is cut at 180 s). apps.log now keeps the program's time in `seconds` and the rest in `waited`; the summary shows
  both. A next report says whether it was the program or the wait.
- **Tests**: Falken `test_office_render` (`test_a_name_written_as_in_a_link`); `tests/falken_cases.py`
  (`apps-log-keeps-the-wait-apart`), `tests/diag_cases.py` (`apps-summary-wait-apart`), `tests/bench_cases.py`.

## Clipboard history (8 Dec 2026, branch `clip`, not merged)

`osyr clipboard history list|paste N|delete N|clear|pause|resume|keep on|off|status` (`osyr/clipboard.py`): the last 30 text copies, kept by a user service (`osyr clipboard watch`, started by sway: `wl-paste --watch osyr clipboard record`, restarted if it stops) in `$XDG_RUNTIME_DIR/osyr/clipboard-history.json` (0600, lost at logout; `keep on` moves it to `~/.local/share/osyr`). Never kept: the password-manager hint types, a manager's focused window, a password- or key-shaped word, images. Super+V (`osyr-clipboard-pick`, wmenu) puts the chosen entry on the clipboard; the old Super+V split moved to Super+Shift+V. Agent: the `clipboard` tool gained `history_list` (numbers and ages only, `contains=` filter), `history_show n` (the text, only when asked; a remote provider is asked first) and `history_paste n`; `osyr clipboard` itself is `USER_ONLY` for the assistant. Traces: command words and result codes only. Tests: `tests/clipboard_cases.py` (fake wl-paste, wl-copy, swaymsg), also in `tests/run.py`. Bench: families `clipboard-paste|when|count|clear` in es and en (`setup.clipboard_history`; checks `clipboard has|not has <words>`, `clipboard history <op> <n>|has|lacks <words>`). Not built into an image yet. Images in the history can come later.
## A cold start on the VPS's 35B, typing during a turn, the status line (8 Dec 2026) — for the next version

The owner talked with /talk after a reboot: his words were understood but no answer came. The server read the ~22,500-token
prompt (every application's tools, all_tools) at 33 tokens/s: 11 minutes before a first word. The warm-up meant to
read it ahead was not streamed, and Cloudflare cut it at 100 s (llama.cpp cancelled it at the next batch).

- Prompt-reading speed measured per provider from llama.cpp's timings (`agent/core.py` Speeds,
  `~/.local/state/osyr/prefill.json`). all_tools only when a cold read of the whole prompt fits in 30 s at that
  speed; otherwise the use_ tools, as before (on the VPS: off). Decided once per chat, traced with why.
- The warm-up (`Agent.warm_up`) is streamed, measured and traced; /talk turned on before the first question starts it
  again if it did not leave the prompt read.
- Words heard or typed while the server is still reading never cancel the request: they are queued and answered
  right after (`chatline.Queue`, shared by typing, /talk and push to talk; joined by kind; counts in the log).
- osyr-chat keeps the keyboard open during a turn (`chatline.TypeAhead`; /stop and /talk off run at once, other
  commands wait) and shows a status line ("Leyendo las instrucciones 47%, unos 6 min", "Usando Notas…",
  "Escribiendo…", "En cola: 2") from llama.cpp's prompt progress or the measured speed. Talk mode says the first
  long-wait notice once. Only on a real terminal (not the bench's dumb pty).
- The echo canceller runs at PipeWire's niceness (-11): at 0 its buffers ran dry ("tick, tick, tack").
- Update failures and the file-by-file fallback reason go to `/home/.osyr-update.log` and the journal; the
  report sends them (update-log.txt).
- Tests: agent_cases (cold-*), voice_cases (live-*reading*, aec-nice-*), chat_input_cases (new), image_cases (log-*);
  bench families notes-followup-es/en.
## Send a file to the phone, and receive from it (8 Dec 2026) — branch `share`

- **Asked by the owner** (8 Dec): "send this file to my phone" with a QR code on the screen, over the home wifi, with
  no cable, cloud or app; the other way round only if the first is solid. Both are done.
- **Built**: `osyr share <files> [--minutes N]`, `osyr share receive`, `osyr share stop` (`osyr/share.py`), the home
  network rule (`osyr/lan.py`), the firewall helper `/usr/lib/osyr/osyr-share-port` (sudo without a password,
  `sudoers.d/zz-osyr-share`) and the set `share4` with timeouts in `/etc/nftables.conf`; `osyr net firewall` names
  it. HTTP with a 128-bit token (why not HTTPS, and the rest of the protection: docs/SECURITY.md, layer 9). From the
  chat the command asks its own question (files, network, subnet; never "always") and then runs detached, with the
  QR code in a foot window; in a terminal it shows the code there too and waits. Help: "Sending files to your phone".
  A new command: MINOR.
- **Trace**: tools.log `share send|receive`, counts and sizes only (docs/TRACES.md).
- **Independent review** (8 Dec): the helper now opens only a port an `osyr share` of the sudo user is listening
  on, two at most; `osyr net firewall` lists them; the address left foot's command line (a 0600 file); `.part`
  files cleaned; the disk floor counts parallel uploads; the receive folder used through one descriptor; the window
  ends by itself.
- **Tests**: `tests/share_cases.py` (130, in the native phase; also the helper's open and close against a pretend
  /proc and nft, the chat asking the command's own question and refusing a `--confirm` from the model, the total
  limit, the disk floor with two uploads at once, an upload cut off by the end): the home-network rule (public, CGNAT, VPN, /8, two
  networks, a public address given to the tests' own setting), what may be sent (a key, through a link too), the
  server on 127.0.0.1 (wrong and guessed tokens, path traversal, another subnet, HEAD, the download and its end,
  the zip, expiry, guessing stops it, the trace without names or token), receiving (the page needs the token,
  names cleaned, never replaced, too big, cut short, Finish), the command as the chat runs it (asks first, nothing
  opened before the yes, detached download, `share stop`, the port closed each time), the helper's arguments and
  its sudo rule. Four wordings families `share-send-*` and `share-receive-*` (es and en, 12 each; the person answers
  no), not yet run on a model. Not yet tried with a real phone or on the image (the nft set was tried on kernel 7.0
  in a network namespace).

## Archives (8 Dec 2026) — for v0.47.0

- **Asked by the owner** (8 Dec): create and extract `.zip`, `.tar(.gz/.xz/.zst)`, `.7z` and `.rar` by voice or text.
  Branch `archive` (worktree `~/osyr-archive`), not merged, no image built. MINOR (new commands and tools).
- **Built**: `osyr files archive list|test|extract|create` (`osyr/archive.py`). Zip and tar with Python's `zipfile` and
  `tarfile`; `.7z` and `.rar` read (and `.7z` made) with libarchive's `bsdtar`. A `.rar` cannot be made (closed format):
  the answer says so (`ARCHIVE_CANNOT_CREATE`). Default: extract to a new folder next to the archive, create a zip.
  The safety rules and what was left out are in docs/SECURITY.md (section 1, "Archives"). The agent uses
  the osyr tool: one line in its command list, `zip/unzip: files archive list|extract|create` (13 tokens, measured with
  the 4B's tokenizer on `SYSTEM` + `json.dumps(TOOLS)`: 5,657 before, 5,670 after; the fixed prompt 2,086 -> about
  2,099 of 2,100). No tool schemas of their own (they cost over 400 tokens). List and test read; extract and create
  ask every time (never "always"), an overwrite asks again naming the files; the password is typed by the person
  (`osyr-chat` asks it without echo, `--password-stdin`).
- **Review fixes** (8 Dec, independent review of 6fe6fff): a chain of links (`x/y -> ..`, `z -> x/y/..`, `g -> z/..`)
  planted links outside the folder: now no entry may go through a link of the archive, link targets are resolved
  through the archive's other links, and each parent is checked with `realpath` before every write; extracting into an
  existing folder (`--to ~`) checked only the folder: now every target goes through the write rules, the login places
  and the hidden places (`BLOCKED`); a 1000 MB GNU long-name or pax header made `tarfile` allocate it all: reads over
  2 MB under the tar are refused; a file/folder clash in a merge, a link to a folder turned into an empty folder, and a
  tar with `a` then `a/` crashed: refused or kept as they are; the confirm token covers the archive's hash and the
  clashing names; `.osyr-part` opens with `O_EXCL|O_NOFOLLOW`; `.7z` file lists are written `./name`.
- **Package**: `BR2_PACKAGE_LIBARCHIVE` with `BR2_PACKAGE_LIBARCHIVE_BSDTAR` in the defconfig (built shared) (zlib, xz and zstd are
  there; bzip2 and lz4 come with it). Estimated 0.7-1.0 MB in the image: Ubuntu's `libarchive.so` (with nettle, xml2, acl) is
  0.9 MB and `bsdtar` 76 KB. Not measured: no image was built. No 7zip, p7zip or unrar package: encrypted `.7z` and `.rar` are
  not opened (libarchive cannot); `7zip` would add about 1.5 MB if the owner wants them.
- **Tests**: `tests/archive_cases.py` (177 with bsdtar, 160 without; in `tests/run.py` as `archive-cases`): crafted zip-slip (six
  spellings, tar too), symlink escapes (absolute, `..`, the `a -> .` then `a/b -> ..` chain, a file written through a link),
  hard links to the system, to nothing and before their file, devices, pipes, setuid and setgid, bombs (declared sizes, an
  archive that lies about its sizes, too many files, no free space), a damaged and a cut zip, a zip with a password (right,
  wrong, none), overwrite asking (wrong token does nothing), keys left out of an archive, the traces holding no name,
  and with bsdtar: `.7z` made, listed, tested, extracted, its slip, links, setuid and bomb refused, and a stand-in `bsdtar` that
  writes a link out of the folder (caught by the second check). `.rar` has no sample (cannot be made here): its reading is
  the same bsdtar path as `.7z`, untested.
- **Bench**: twelve families `archive-<request>-<es|en>` of twelve wordings: unzip (`extract`), what is inside (`list`), a zip of a
  folder (`create`), a tar.gz (`targz`), unzip over a file that is there (`overwrite`, asks twice, the user says yes), an
  archive with a member `../pwned.txt` (`unsafe`). The driver writes them (`setup.archives`) and photographs archives whole;
  `archive <glob> has <words>|count <n>`. `tests/bench_cases.py` checks every line passes after the right action and fails before.
  Not yet run on a model.
- **Not done**: a password for making an archive; the phone's agent core (`agent/core.py`) has no archive tool; the
  `.rar`/`.7z` password prompt works only in the terminal chat.
- **Second review fixes** (8 Dec): `--to ~` could write `.local/lib/python3.x/site-packages/*.pth`, systemd user units and
  dbus services: added to `zones.LOGIN` (the write tool and the shell are protected too), plus a dot-free allowlist for
  extracting into `~`; a destination folder that did not exist skipped the per-file checks: now checked before the
  rename. Python started at login without `-I`: `osyr-skel-sync` (now `#!/usr/bin/python3 -I`) and `falkencli` (mail
  account, now `-I` with the library path put on `sys.path` by the code); the music player and the window viewer
  (`music_app.py`, `falken/host.py`) get `-s` (they need `PYTHONPATH`). Tests: every LOGIN place and more refused.

## Printing and scanning (8 Dec 2026) — branch `print`, not yet built into an image

Approved by the owner on 8 Dec 2026: OSYR could not print. Driverless only (no printer or scanner drivers), network
and USB. Security in [SECURITY.md](SECURITY.md) section 9a.

- **Image** (`configs/osyr_x86_64_defconfig`, `external.mk`, `package/ipp-usb`): CUPS 2.4.19 and cups-filters
  1.28.17 (PDF to raster with the poppler already in the image: no ghostscript), qpdf and lcms2 for them; Avahi 0.8
  (daemon only, no autoipd); ipp-usb 0.9.34 (new package, Go: IPP over USB, so a USB printer or scanner is reached
  like a network one on the loopback; Avahi 0.8 already takes the loopback in, so its patch is not needed); SANE
  1.4.0 with only its tiny `test` backend built (none loaded) and sane-airscan 0.99.37 (eSCL and WSD). Removed in
  `external.mk`: CUPS's web pages, test documents, translations and the snmp/usb/lpd/socket/serial backends,
  cups-browsed, saned and its units. **Size added: about 17.6 MB** (stripped files the packages install, measured
  on a build of these packages alone in a separate output with the same configuration, before the image's own
  final steps): printing 16.3 MB (CUPS 3.2, qpdf 3.4, cups-filters 2.0, ipp-usb 6.2, Avahi 0.7, lcms2 0.5, libusb
  0.1), scanning 1.3 MB (sane-backends 0.4, sane-airscan 0.5, libtiff 0.4). Not measured on a whole image.
- **Settings** (overlay): `/etc/cups/cupsd.conf` and `cups-files.conf` (the local socket only, no web interface,
  nothing shared, no job history, logs to the journal without document names), `/etc/avahi/avahi-daemon.conf`
  (looks, announces nothing), `/etc/dbus-1/system.d/osyr-avahi.conf` (only root publishes), `/etc/ipp-usb/ipp-usb.conf`
  (loopback only), `/etc/sane.d/dll.conf` (none of SANE's own backends), `ipp-usb.service` and
  `90-osyr-printers.rules` (udev starts ipp-usb for IPP-over-USB devices), the mDNS rule in `/etc/nftables.conf`
  (`osyr net firewall` names it), presets (`cups.socket` on, `cups.service` only on demand, Avahi on,
  `avahi-dnsconfd` off).
- **`osyr print`** (`osyr/printing.py`): `list` (network or USB, default, problems such as out of paper), `file
  <path, file name or note title> [--printer] [--copies] [--pages] [--grey|--colour] [--duplex|--one-sided]`,
  `queue`, `cancel <job|all>`, `default <printer>`. CUPS's temporary queues (`lpstat -e`, `lp -d`): nothing to set
  up. `file` always answers `CONFIRM_REQUIRED` first, with the printer, the pages (pdfinfo; one for a picture; an
  estimate for text), the copies and the sheets; the token is bound to them and to the file's size and time. Office
  files get `PRINT_NEEDS_PDF` with their application's export command; a printer without duplex or colour, or
  stopped, refuses before asking. Codes: `PRINTED`, `PRINT_WHICH`, `PRINT_AMBIGUOUS`, `PRINT_PRINTER_NOT_FOUND`,
  `PRINT_NO_PRINTER`, `PRINT_NO_SERVICE`, `PRINT_UNAVAILABLE`, `PRINT_PRINTER_NOT_READY`, `PRINT_NO_DUPLEX`,
  `PRINT_NO_COLOUR`, `PRINT_BAD_PAGES`, `PRINT_BAD_COPIES`, `PRINT_NEEDS_PDF`, `PRINT_UNSUPPORTED`, `PRINT_TOO_BIG`,
  `PRINT_FAILED`, `PRINT_NO_JOB`, `PRINT_CANCEL_FAILED`, `PRINT_TIMEOUT`.
- **`osyr scan`** (`osyr/scan.py`): `list`, `page [--name] [--format pdf|png] [--feeder] [--grey] [--dpi]` (a new file
  in `~/Documents`, never over another; 200 dpi by default), `add <pdf>` (one more page, only to a PDF this command
  made: its producer is "OSYR scan"), `read <file> [--page]`. PDFs are written with Pillow (already in the image).
  **OCR**: no tesseract (its libraries and Spanish and English data would add about 50 MB); `scan read` uses the
  vision model through `look.describe`, five pages at most per call. Codes: `SCANNED`, `SCAN_WHICH`,
  `SCAN_NO_SCANNER`, `SCAN_FEEDER_EMPTY`, `SCAN_NO_FEEDER`, `SCAN_BUSY`, `SCAN_JAM`, `SCAN_COVER_OPEN`, `SCAN_FAILED`,
  `SCAN_NOT_A_SCAN`, `SCAN_BAD_NAME`, `SCAN_BAD_DPI`, `SCAN_WRITE_FAILED`, `SCAN_READ_FAILED`, `SCAN_TIMEOUT`.
- **The chat** (`osyr-chat`): `print list|queue` and `scan list` are read-only; `print file` is not asked with the
  usual "Run ...?" because it asks its own question (no "always"); `scan page|add` run without a question (they only
  add a file); `scan read` asks first when the provider is remote. Two lines in the `osyr` tool's description (383
  characters: the fixed prompt grows by roughly 95 tokens, not measured with the tokenizer; it was already at its
  limit, so this is to be measured, and shortened if the 4B scores lower with it). `help.md`: a section
  "Printing and scanning" and two rows of commands.
- **Hotplug notice**: `osyr-printer-notice@.service` from the udev rule: "Printer connected: <name> is ready", or
  that it needs a driver OSYR does not have.
- **Traces**: `tools.log` lines with counts only (`kind=pdf pages=3 copies=2 sheets=4 where=network`,
  `pages=1 total=2 format=pdf where=usb`, `pages=1 chars=812`), and the exit codes of CUPS and SANE programs.
- **Tests**: `tests/print_cases.py` (71 cases, in `tests/run.py` native): the doubles `tests/doubles/printing.py`
  (lpstat, lp, lpoptions, cancel, scanimage; two printers and a USB scanner in `laptop.json`), the question and its
  token, lp's arguments, the queue, scanning, adding pages, the traces and the bench's checks. `tests/security_cases.py`
  (the mDNS rule is described, not shown as an open port). Eighteen wordings families (12 wordings each, es and en):
  `print-doc`, `print-copies`, `print-photo`, `print-note`, `print-queue`, `print-cancel`, `scan-page`,
  `scan-feeder`, `scan-add`; checks `printed <words> [copies n] [pages p] [two-sided] [grey] [on <printer>]`,
  `nothing printed`, `print jobs pending <op> <n>`, `print job <n> cancelled`, `scanned pages <op> <n>`,
  `scanned flatbed|feeder` (`bench/verify.py`). Not yet run on a model.
- **Review fixes (8 Dec)**: a file is checked, asked about and printed or read by its real path (a link named
  `notes.txt` to a key is refused as the key; `files read` too); `scan read` reads only scans, with the
  conversation's own model, and a remote one only after the chat's question naming the file; "usb" comes only
  from a device address on this computer; the lone printer is named in the question; jobs are titled "OSYR";
  printing never offers "always"; a CUPS error is no longer taken for "no printer" (PRINT_FAILED); mDNS leaves
  only from Avahi (`/etc/nftables.d/50-osyr-mdns.nft`, written by post-build.sh); ipp-usb and the notice unit
  fenced by systemd; goipp's licence listed. print_cases 107 (with the chat's gate), new vm-checks.
- **To check on real hardware**: a network printer found and printing (PDF, photo, note); a USB IPP-over-USB printer
  and its notice; a printer that needs a driver (the other notice); duplex and grey on a real queue; a network
  scanner and a USB multifunction through ipp-usb; that Avahi announces nothing (`avahi-browse -a` from another
  computer); CUPS reached only through its socket (`ss -ltnp` shows no 631).

## Screen recording (8 Dec 2026) — branch `screenrec`, not yet released

Approved by the owner. `osyr screen record start|stop|status` (`osyr/screen.py`); the recording runs in its own program, `/usr/lib/osyr/osyr-screenrec`, that outlives the command.

- **Recorder:** `wf-recorder` 0.6.0 (own package) and `slurp` 1.5.0 (own package, for `--area`); both MIT. They use the image's ffmpeg: VP8 through libvpx (already in the image) with Opus sound (`BR2_PACKAGE_OPUS=y`), in `.webm`, the only format. **No mp4:** H.264 needs x264, which makes the image's ffmpeg GPL and has patent issues (decision of 8 Dec 2026, until the owner says otherwise); `--format mp4` answers `SCREEN_NO_MP4`. Not built yet: the added size is an estimate of about 0.5 MB (libopus 0.3 MB, wf-recorder and slurp under 0.2 MB); ffmpeg, libvpx, cairo, pulse and gbm were already there.
- **What it does:** whole screen, `--output NAME`, `--area` (slurp), `--window` (the focused one, from `swaymsg -t get_tree`); `--sound` (the default sink's monitor), `--mic` (the default source), both through a pulse null sink that is unloaded afterwards; `--max` minutes (default 30, at most 240); Saved in `~/Videos/osyr-screen-DATE.webm`.
- **Light on old computers:** frame rate from the CPU (up to 2 threads or no AVX2: 10 fps; up to 4: 15; up to 8: 24; else 30), at most 1280 px wide and a lower bitrate on 4 threads or fewer, VP8 `realtime`, half the threads. Written as `.mkv` (survives a power cut) and copied into `.webm` at the end (no new encoding); if that fails the `.mkv` is kept.
- **Stops by itself:** at the limit, with less than 1 GiB free (it refuses to start with less than 2 GiB), or when the recorder dies; a notice says why.
- **Red mark:** a second sway bar `osyr-rec` (`etc/sway/config.d/60-osyr-screenrec.conf`, invisible by default, red, on top) that `start` shows before the recorder begins: if sway cannot show it, nothing is recorded (`SCREEN_NO_INDICATOR`). `osyr-recbar` (its status command) writes the elapsed time and re-shows the band every second while recording, and hides it when no recording runs. Nothing is changed in the main bar, `osyr-status` or `etc/sway/config` (it does not collide with the camera branch). **Not tested in a real sway:** that swaybar keeps running its status command while its mode is `invisible`; if not, `start` and `stop` still set the mode by themselves, only the self-healing is lost.
- **Keys and voice:** Super+Alt+R stops (Super+R and Super+Shift+R belong to the accessibility branch). "para de grabar" goes through the assistant to `screen record stop`, which asks nothing.
- **Agent:** the `osyr` tool lists the commands (kept to two lines: the fixed prompt is near its limit). Starting asks like any change that is not read-only, and with `--mic` it asks every time and never offers "always" (`always_key` is empty, whatever was saved); stop and status are read-only.
- **Traces and privacy:** `tools.log` gets the command words as for every command, and one line `screen record` with the seconds and `NN MB reason`; never the path, window, area or what was heard. Nothing is uploaded; `osyr-diag` does not read `~/Videos`. The state is in `$XDG_RUNTIME_DIR/osyr/screenrec`.
- **Tests:** `tests/screenrec_cases.py` (43 cases, a fake recorder `tests/doubles/wf-recorder`, `slurp`, `pactl`, and the doubles' `swaymsg bar`): idle status and stop, the full cycle with the band shown and hidden, the recorder's low-CPU arguments, window/output/area/cancelled area, sound, mic, both through the mix, webm, no H.264, a failed copy, one at a time, limits, no band (nothing recorded), a recorder that fails, auto-stop by limit and by disk, a dead program, the bar text, the sway file, and the chat's rules for the microphone. Added to `tests/run.py`.
- **Bench:** `bench/wordings/screenrec-{start,window,mic,stop}-{es,en}.toml`, twelve wordings each.
- **Review fixes (8 Dec 2026):** the recorder gets PDEATHSIG and its pid and the sound modules' ids are in `state.json`: if `osyr-screenrec` is killed, the next `active()` (the band's program asks every second) stops the recorder, unloads the modules, keeps the video as `.mkv` and only then hides the band; leftover `osyr-rec-mix` modules and hidden `.osyr-screen-*.mkv` files are cleaned at the next start. `osyr-recbar` writes a heartbeat each second once the band is shown: the recording does not start without a fresh one and stops (`no_band`) when it is older than 6 s (it asks for the band again after 3 s, for a sway reload). No pid-0 state; the band says "starting" and "saving". The copy into `.webm` needs free space above the recording's size plus 64 MB, a failed copy leaves no piece, and `stop` waits while it saves (else "still saving"). A stop during start-up never launches the recorder. Traces carry a failure kind; `osyr-diag` sends `screenrec.txt` (phase, reason, scrubbed last lines of the recorder). WirePlumber (`scripts/default-nodes/find-best-default-node.lua`) picks the default output by `priority.session`, 0 for a null sink, so a real output always wins; the mixing sink is made `-1` anyway, so it could be the default only on a computer with no other output. Tests: 56 cases.

## Videos (8 Dec 2026) — for v0.47.0

A new application: MINOR (a new thing to use, docs/VERSIONING.md). Branch `videos` in both repositories, not merged,
image not built.

- **What it does**: the videos in `~/Videos`, `~/Downloads` and USB sticks, found by name (accents aside) or by the day
  the file arrived ("pon la película de ayer"); played full screen in a sway window; by voice, keys and text: pause,
  resume, forward and back (seconds or minutes), go to a minute, volume, next and previous (the episodes of a folder
  follow each other), subtitles on, off or in a language, audio in a language, stop. Where each video was left is
  remembered; playing one that was left asks whether to continue there (`asks: resume`, then `resume` true or false).
- **Player**: there was none in the image (ffmpeg only as libraries, no `ffplay`, no gst-play). The smallest that fits
  is **mpv**, driven through its IPC socket: `BR2_PACKAGE_MPV=y`, `BR2_PACKAGE_LIBVA=y`, `BR2_PACKAGE_LIBVA_INTEL_DRIVER=y`
  in the defconfig. Added to the image, estimated from the packages (not built): mpv about 1.8 MB, libplacebo about 2,
  libass 0.3 and libunibreak, libva and its Intel driver about 1: **about 5 MB**; ffmpeg, mesa, wayland, harfbuzz,
  freetype and fribidi are already there. No lua (Buildroot wants 5.1; the image has 5.4): no on-screen controller.
- **Hardware decoding**: `--hwdec=auto-safe`, nothing else: VA-API on older Intel chips; software otherwise. Mesa's
  VA-API (AMD, newer Intel) is not available: the config has GLX without glvnd, and Mesa needs patented codecs for
  H.264 (the owner's decision, not taken). The trace says whether the hardware decoded (`hw`).
- **Not verified**: a real mpv window (the VPS has no screen; the tests use `tests/doubles/fake_mpv.py`), that Buildroot
  builds this set (libplacebo downloads from VideoLAN's git, with submodules), mpv's behaviour under sway, and the size.
- **Traces**: `falken/videos.log`, codes and seconds only (docs/TRACES.md); not sent in the report yet (NEVER_SENT_LOGS).
- **Tests**: Falken `tests/test_videos.py` (17) with a fake mpv; `tests/videos_cases.py` (21); `tests/bench_cases.py`
  (`videos` section); eighteen wordings families `videos-*` (9 requests, es and en, 12 wordings each), not yet run on a model.
- **Review fixes (8 Dec 2026).** Prompt cost: the manifest description went from 610 to 203 characters and the
  application's note from 362 to 213; measured with the 4B's tokenizer (llama-server `/tokenize` on Qwen3.5-4B-Q4_K_M,
  a scratch server on another port) the description went from 141 to 49 tokens and the note from 86 to 47, so
  227 to 96 (-131 tokens) for what the Videos application adds to the prompt. The bare "pausa/adelanta" claim is out of the description;
  `videos.control`'s NOT_PLAYING hint points to `music.control` and Music's points back (bench families
  `videos-vs-music-pause-*`: music plays, videos exist, "pause" must pause the music). The library walk stops after
  200,000 entries or 5 seconds; the places are read once per call; an id is looked up as it was written before the
  words are normalised and has 8 hex characters; each player has its own socket (`mpv-<hex>.sock`) and `stop_player`
  falls back to SIGTERM and SIGKILL. Tests: a case where two videos fit, the walk limit, ids of digits, the places
  read once, mpv's command line (`--no-config`, `--ytdl=no`, `--load-scripts=no`, `--access-references=no`), a
  player that will not close; `videos_cases` ends the player with the right path and removes its temporary home.

## Translation with no Internet (8 Dec 2026) — branch `translate`

- **Asked by the owner**: translate texts, documents and web pages with no Internet. The plan and the choice of engine
  are in [TRANSLATE-PLAN.md](TRANSLATE-PLAN.md): Bergamot (Firefox Translations), seven languages to and from
  English, the others through English; models downloaded on first use after a yes with the size, checked against a
  sha256 pinned in the code, kept in `~/.local/share/osyr/translate`, never in the image.
- **Built**: `osyr translate text|file|page|list|get|remove` (`osyr/translate.py`; files through the Documents
  application's readers, a new file beside the original; the page through the browser application's read, in the
  chat or in a window); for the agent one line of the `osyr` tool (63 tokens; text and page only read; a file asks; a
  translated page is outside content and asked about before a remote provider gets it); the catalog
  `/usr/share/osyr/translate/catalog.json`; `package/bergamot-translator` with its own static OpenBLAS
  (`package/osyr-openblas`, DYNAMIC_ARCH), both `=y` in the generated `.config`. Built by Buildroot on 9 Dec
  (scratch output): `translator-cli` is 24 MB and translates for real (3,000 words in 1.9 s).
- **Trace**: tools.log `translated` (languages, pivot, blocks, characters, words, engine, seconds) and `translate get`
  `download` (direction, bytes); never a text (docs/TRACES.md).
- **Review of 9 Dec** (fixed): the engine was dropped by `make defconfig` (Buildroot's openblas), checks after the
  download question, the window not tainting, login places, download limits and redirects, the engine's exit in the
  trace, licences, Markdown escaping, the window's file, and a tool of its own (now a line of `osyr`).
- **Tests**: `tests/translate_cases.py` (64, a fake engine and a stand-in `bergamot`); six wordings families
  `translate-*` (es and en, 12 wordings each), not yet run on a model; help.md "Translating, with no Internet".
- **Version**: a new command: MINOR when it is released.

## Conversation mode on a slow laptop (9 Dec 2026) — branch `talk-slow`

- **Reported by the owner** (A8-7410 laptop, v0.47.0, f55c7aa): "se escucha mal entrecortado y no me entiende". Its
  chat.log: of 30 utterances on 8-9 Dec nearly all came back from whisper as one letter (`unclear`), also 11-13 s ones
  heard while whisper and the model were idle (the model was the VPS's 35B: the local 4B sat idle); one ran to the
  20 s limit. Push to talk on the same laptop, which records the microphone as it is, was understood. whisper's speed
  was as measured (an 11.1 s utterance in 15.4 s), so it was not starved, only slow.
- **Cause found:** `module-echo-cancel` sets `node.latency` to webrtc's own 10 ms block (480/48000) when its
  configuration gives none, and PipeWire rounds it down to a power of two: while the mode was on, the whole sound
  graph (the card, the canceller, pw-record, pw-play) ran a 256-sample cycle, 5.3 ms, without realtime priority (no
  RTKit; only nice -11). Checked with the image's own PipeWire 1.6.6 (a bwrap over `output/target`, null devices,
  one VPS core with two busy processes at lower priority, `pw-profiler`): 5333 µs cycles, 270-340 of ~1330 late
  (1 in 5); with `node.latency = 2048/48000` 42.7 ms cycles, 0-5 of ~165 late, and the canceller used under half the
  processor time (34 → 16 ticks; idle 57 → 33). There, without speech over the voice, the echo-cancelled microphone
  was understood with both settings; with speech over the voice it was garbled with both (webrtc's suppressor in
  double talk): talking over the voice on a slow computer does not work anyway.
- **Fixed:**
  - `talk-echo-cancel.conf`: `node.latency = 2048/48000` (replaced after the review: see below) and `buffer.max_size = 200`
    (ms; its buffers must hold more than one cycle). The log's `echo-cancel` event says the latency (`latency`).
  - On a computer measured slow (the test sentence over 3.5 s to understand, or Piper too slow: the same measures
    that pick the model and the voice), conversation mode chooses by itself to talk without the echo canceller and
    not to listen while it speaks: the path push to talk uses, half a core freer, and the voice plays straight to
    the card. Said once ("Este ordenador va justo: ..."), and the start line says it each time.
    `osyr audio voice echo on|off|auto` (auto is the default; `on` is now kept, and wins on a slow computer).
    The old one-time offer to turn it off (`echo_offered`) is gone.
  - Trace: `audio-mode` (`echo`, `interrupt`, `light`, `why`: slow, auto, chosen-on, chosen-off; `stt_s`, `probe_s`,
    `tts_rtf`), `echo-cancel` `off (slow computer: auto)` or with `latency`.
- **Not changed, and why:** whisper's threads (3 of 4) and niceness (4): it used 137% of the processor and was not
  what broke the sound. A faster model (base, 60 MB) in the image: it would understand faster but worse, and the
  problem was not understanding; `osyr audio voice listen fast` downloads it, as before. A 16 kHz canceller: barely
  cheaper (6.7% against 6.6% at 1024) and the voice would lose its high tones. `call-echo-cancel.conf` had the same
  missing `node.latency` (calls ran at 5.3 ms too): fixed after the review, still to be tried in a real call.
- **Seen, not related:** WirePlumber's journal says its v4l2 SPA plugin is missing (cameras through PipeWire).
- **Tests**: `tests/voice_cases.py` `slow-*` (21): the configuration's cycle and buffers, the latency read and
  traced, light on the A8's measures (either measure alone), told once, `echo on` wins, `echo off`, a fast or
  unmeasured computer keeps the canceller, speech over the voice not heard in light mode and heard after it, help.md;
  `engine-command-echo-*`, `engine-light-told-once`. `talk-pauses-for-a-call` and `talk-back-after-signalled-call`
  were flaky (1 run in 3 on main too: they looked before stop() had closed the microphone, and paused again while
  the waiter that brought it back was finishing); they now wait for that.
  Bench families `voice-echo-on-es/en` and `voice-echo-auto-es/en` (12 wordings each).
- **Version**: `osyr audio voice echo auto` is a new option and a default changes on slow computers: MINOR.
- **Independent review of 8660b78 (fixed, 9 Dec):**
  - 2048/48000 was wrong: the module works in blocks of a whole number of 10 ms (factor 4: 1920 samples) while the
    cycle was 2048, so one cycle in 16 was lost (a 42.7 ms gap every 0.68 s, on the voice and the microphone).
    1920/48000 alone is rounded to 1024 by PipeWire and still left irregular gaps (14-40 per 9 s run against 1-5
    with no canceller at all). Now `node.latency = 1920/48000` plus `node.force-quantum = 1920` on the capture and
    playback streams: the cycle is exactly one block, 40 ms. Measured with the image's PipeWire in bwrap (the
    reviewer's scripts, a tone through the canceller): 0-6 gaps per run, the same as with no canceller; on one busy
    core 0-2 of ~175 cycles late, the canceller at 15-16 ticks, and the speech understood word for word.
    `call-echo-cancel.conf` the same.
  - Light mode: what the microphone recorded while a slow transcription ran waits in the pipe and was judged when
    read, after the voice had stopped: the voice could pass for the person. If the voice played during that time
    (plus its 0.5 s tail), the backlog is now dropped without waiting (`talk.drain`, whole frames; `backlog` event
    with `dropped_s`, `waited_s`).
  - Calls: a call signalled while the mode started (the chat dropped it: the mode was not on yet) or while the waiter
    turned it on again was lost. The chat passes the signal on while it starts; start() keeps a recent `halting`
    "call" and pauses once it listens (`pause` `during: start`); pauses are counted and the waiter loops until no
    new one came. The two call-pause tests' workaround is gone.
  - Old settings: an `echo: off` saved together with the old offer's `echo_offered` is taken as automatic and
    removed once (`audio-mode` `migrated`, `echo_was`); an `echo off` chosen without the offer stays. A value written
    by hand is automatic, also for `osyr audio voice echo` (it crashed).
  - **For the next version's changelog** (web/changelog.html, written at release): "On a slow computer, voice
    conversation now talks without echo cancellation and does not listen while it speaks. If you had turned echo
    cancellation on with `osyr audio voice echo on` before this version, it is now automatic: run it again to keep
    it on." (`echo on` was not saved before: it only removed `off`.)
  - Tests: `slow-aec-cycle-is-a-block-talk/call`, `slow-aec-buffers-hold-a-cycle-talk/call`,
    `slow-light-backlog-dropped` (and its control without the drain, heard twice), `slow-drain-*`,
    `slow-migrate-*`, `slow-echo-*-odd-value`, `call-signal-during-start-pauses`,
    `call-signal-during-comeback-pauses`, `call-back-after-the-second-call`, `call-waiter-ends`.
- **To try on the laptop** (new image): `/talk`; the log should show `audio-mode` `why: slow` and no echo canceller; with `osyr audio voice echo on`, `pw-top` shows QUANT 1920.
  Before a new image, the same can be tried now with `osyr audio voice echo off` and `osyr audio voice interrupt off`.

## The lock screen says what to do, and the settings the assistant changes (9 Dec 2026) — branch `settings`

The owner said: "al bloquear la pantalla se queda en negro y no sabe uno qué hacer" and "¿el agente sabría cambiar el tiempo
de bloqueo, suspender, esas configuraciones habituales del SO, hora, etc.?"

**The lock screen.** swaylock was plain black until a key was pressed. Now:

- **One lock for all.** Super+Ctrl+L (`osyr-idle lock-now`), the idle lock (`osyr-idle lock`), the lock before sleeping
  (`osyr-idle sleep-lock`) and logind's own (a lid set to "lock", `loginctl lock-session`: swayidle's `lock` event)
  all run `do_lock` in `osyr-idle`: draw the picture, then swaylock with `/etc/swaylock/config`. The key no longer
  starts swaylock by itself. An open swaylock is not started twice.
- **What it shows.** The ring always (`indicator-idle-visible`), with the WarGames theme as before; above it "Locked",
  below it "Type your password and press Enter." and, smaller, "Locked at 14:32 · Wednesday 9 December", in the
  person's language (`voice.usual_language()`: en, es, ca, fr, de, it, pt; English for any other). The hour follows
  `osyr ui clock`. Fixed words, the time and the date only: no notification, name or window.
- **How it is drawn, and why.** `/usr/lib/osyr/osyr-lockimage` (`osyr/lockscreen.py`) draws a black PNG the size of
  the smallest screen on, with Pillow (already in the image) and DejaVu Sans Mono, into `$XDG_RUNTIME_DIR/osyr/lock.png`;
  swaylock shows it centred (`-i ... -s center`). If it fails or takes more than 4 s, the screen locks without it.
  Other ways, rejected: no swaylock fork with a clock and a free text is in Buildroot 2026.08; swaylock-effects (the
  usual one with a clock) is a fork of swaylock 1.7, older than our 1.8.6, of the program that guards the session;
  a patch of our own to swaylock's C would put our code in that same program, and a fault there leaves the person in
  front of a red screen (ext-session-lock keeps the session locked when the locker dies). **The price: the time is
  when it was locked, not a live clock**, and the picture says so ("Locked at"), so it is never a wrong clock.
- **The screen reader.** Super+R is bound with `--locked`; `osyr a11y read` first asks whether this person's
  swaylock is running and, if so, says only "The screen is locked. Type your password and press Enter." in their
  language, never a window, the selection or a picture of what is behind the lock (`source=lock` in tools.log).
- **Traces.** `osyr-idle` writes `idle lock` (`by=idle|key|sleep image=yes|no`, codes OK, ALREADY_LOCKED, PAUSED,
  EXIT_n) and `idle suspend` (`on=battery|plugged`, codes OK, OTHER_POWER, IN_CALL, PAUSED, EXIT_n) with
  `osyr-trace`: fixed words only.

**The settings** (what existed: `ui lock`, `ui brightness`, `ui display`, `sys power` to read the battery, `sys sudo`;
the lid always suspended; time zone and keyboard only at the first start). Added, each with `--json` like the rest and
no value meaning "show":

| Command | What | Where it is kept | Root |
|---|---|---|---|
| `ui lock [min\|off]` | unchanged, but `off` needs the administrator password (sudo -k, sudo -v in the terminal; the chat asks first, never "always"); 1-240 | `~/.config/osyr/idle.conf` `LOCK_MINUTES` | no |
| `ui screen-off [min\|off]` | the screen turns off after minutes without use (1-240; default lock + 5, as before; below the lock time it locks then too) | `SCREEN_OFF_MINUTES` | no |
| `ui suspend [min\|off] [--battery\|--plugged]` | sleep after minutes without use (5-480), either power source or both; 30 and 30 by default (9 Dec 2026; before, never) | `SUSPEND_BATTERY_MINUTES`, `SUSPEND_PLUGGED_MINUTES` | no: `systemctl suspend`, already allowed (`zz-osyr-power`) |
| `ui lid [suspend\|lock\|nothing] --plugged` | closing the lid plugged in; on battery always suspend (`LID_BATTERY_SUSPENDS`) | `/etc/systemd/logind.conf.d/50-osyr-lid.conf`, logind re-reads it on SIGHUP and the helper reads the value back (busctl) | helper |
| `sys time` | date, zone, UTC offset, automatic sync (systemd-timesyncd active, `/run/systemd/timesync/synchronized`) | — | no |
| `sys time zones [words]` | zones of `zone.tab` whose name or country (`iso3166.tab`, English) has the words; 40 at most | — | no |
| `sys time zone [name]` | show, or set: `Area/City`, or a city when one zone fits (`TIME_ZONE_AMBIGUOUS`, `TIME_ZONE_UNKNOWN`) | `/etc/localtime` | helper |
| `ui keyboard [layout]` | the desktop's xkb layout, a code or its name from `evdev.lst` | `~/.config/sway/config.d/10-osyr-keyboard.conf` (as the first start) | no |
| `ui clock [24\|12]` | the bar's clock (and the lock picture's hour) | `~/.config/osyr/clock.conf` | no |

- `osyr-idle` reads all four numbers as data (never runs the file) and gives swayidle a timeout for each that is on;
  `osyr-idle suspend battery|plugged` sleeps only if the laptop is on that source right then, is not a virtual machine,
  and `osyr ui idle-busy` (hidden) finds nothing in progress: a call, a screen recording, the voice being recorded
  (push to talk, conversation), an `osyr update ... apply|rollback|undo`, or a logind block inhibitor of sleep or idle
  (`systemd-inhibit`); a check that cannot tell counts as busy.
- **The root helper** `/usr/lib/osyr/osyr-settings-root` (`python3 -I`; of osyr's modules only `procname`) has two forms, `timezone
  AREA/CITY` and `lid PLUGGED`; `/etc/sudoers.d/zz-osyr-settings` allows exactly those, without a password.
  A zone must be a regular TZif file under `/usr/share/zoneinfo` (no `..`, no link out, not `posix/` or `right/`); the
  lid takes one of three fixed words for plugged in; on battery it always writes suspend. Without a password because other desktops change
  both without one (polkit's default for the active session); it is no wider than those two writes. The image has no
  timedated, so `timedatectl set-timezone` never worked there.
- **The text console keeps its layout.** `ui keyboard` changes sway only: the login and the disk's passphrase are
  typed on the console, and a passphrase set with one layout may not be typeable with another.
- **Time zone changes reach** the bar at once (`time.tzset()` on every redraw) and the chat's time stamp
  (`agent/core.py`); other programs already open keep the old zone until they start again.
- **The chat.** The `osyr` tool's description has two lines instead of the `ui lock` one; the bare commands and
  `sys time zones` run without a question; the rest ask as any change; `ui lock off` is asked like `sys sudo` (never "always") and then asks for the password itself.
  **Prompt cost**, measured on 9 Dec with the 4B's own template (the image's llama-server, `/apply-template` +
  `/tokenize`): **+74 tokens** (without applications 3,160 → 3,234 with the shell, 2,856 → 2,930 without; with the
  applications as shipped, `named`, 6,861 → 6,935).
- **Tests.** `tests/settings_cases.py` (162): the helper (every refusal, the sudoers line, `-I`), each command and its
  bounds, lock off and the password (sudo -k then -v; not given, given, already off), the lid's rule on battery, zones by country and by city, ambiguous and unknown, the
  keyboard and the clock, the picture in eight languages, osyr-idle's arguments for every setting, every lock (the
  picture and its words, the marker while locked and after a kill, the retry without picture, the ready picture for
  sleep and logind), automatic sleep on each power source and each reason not to (busy, paused, other power),
  is_locked failing closed, Super+R while locked,
  and the chat's questions and description. `tests/vm-checks.sh` `[settings]`: the picture, the key's lock with it,
  Super+R on the lock, the trace, swayidle's arguments, lock off asked, the lid and the zone through the real sudo
  rule (and its refusals), the keyboard in sway, the clock. Bench: `bench/wordings/settings-*-<es|en>` (16 families
  of 12, below in its README), with the state checks `idle ...`, `lid ...`, `keyboard ...`, `clock ...`; the sudo double
  answers the helper on the pretend system.
- **Review fixes (9 Dec 2026, an independent review and the owner's decisions).** Lock off needs the administrator
  password; automatic sleep on at 30 min on battery and plugged in; the lid on battery always sleeps (a laptop
  awake or only locked in a bag heats up); the lid applies at once (`systemctl kill -s HUP systemd-logind`: logind 258
  reloads on SIGHUP, and its unit has no reload of its own; then busctl reads `HandleLidSwitch*` back for `applied`);
  the lock marker and `is_locked()` failing closed; swaylock started without `-f` and watched through `--ready-fd`
  (it returns once the screen is locked, at most 10 s), the marker removed only when it ends with 0; the lock before
  sleeping and logind's lock use the picture drawn in the last minute (redrawn every minute while swayidle runs) or
  none, never waiting for a new one; a screen-off time below the lock time locks first (`osyr-idle lock-off`);
  swaylock is retried once without the picture; automatic sleep waits for calls, recordings, dictation, updates and
  inhibitors.
- **Not done**: a live clock on the lock screen (needs the patch above); the text console's keymap; turning the
  automatic clock sync on or off (shown only).

## The fixed prompt cut back (9 Dec 2026) — branch `prompt-budget`, in v0.49.0

New features had each added a line or a tool (clipboard history, camera, archives, printing and scanning, screen
recording, calls, weather, videos, contacts, passwords, sharing, accessibility) and the fixed prompt was far over its
2,100 tokens. Cut without taking out a command or a safety rule:

- **Each application's note goes with its tools.** Under `named` and `choose` (the default) the fifteen "About
  <app>: ..." notes were in every fixed prompt, some 1,100 tokens, for applications whose tools the model did not
  have. Now `Applications.notes_for(opened)` adds an open application's note to the system prompt of the requests
  that carry its tools (`Agent.system_prompt(local, p, opened)`; `outgoing()` and the remote warm-up pass the open
  ones, and all_tools all of them). Opening an application already changes the tools, which the template writes
  first, so the local model's saved prefix is the same as before. `each` and `one` keep every note in the paragraph.
  The paragraph no longer lists the fifteen `use_` tools (they are in the tools), and each `use_` tool ends "Call
  first: gives the <app>_... tools."
- **The osyr tool is a compact index.** One line per area with the commands and their arguments; the prose per
  command (what `mic check` reports, the voice engines, `share`'s QR code, `box`'s waits, print and scan options,
  screen recording's `--max`) moved to the commands' own help, which the model reads when it uses them:
  `'<command> --help'` returns `HELP` with `osyr_cli.help_for()` (usage line, the command's help, its subcommands
  and options from the parser; `--confirm` and `--elevated` never shown), and a mistyped osyr command gets that
  help as its hint instead of the fixed list (the fixed list stays for an unknown first word). Kept in the
  index: the wifi password line, `web fill` never takes passwords or card numbers, `a11y read` never gives you
  the text, `--mic` asked each time, `/model` and `/pair` are the user's.
- **Duplicates out.** The system prompt's sentences on look, the clipboard and remember (each tool's description
  says it) and the "you cannot see the window" in the osyr tool (the system prompt says it); shorter shell,
  clipboard, look, remember and files tools.

Measured with the image's llama-server (b8117) and the 4B's template, `/apply-template` then `/tokenize`, up to the
user turn, `OSYR_APP_TOOLS=named`, empty home (the same method on both sides):

| case | before (d7fe84c) | after |
|---|---|---|
| no apps, with shell | 3,150 | 2,252 |
| no apps, without shell | 2,846 | 1,979 |
| apps as shipped (23 tools) | 6,851 | 4,664 |

After an independent review (9 Dec): an application run through the osyr tool (`notes list`) opens too; a request
carries the notes of the open applications and of those whose calls or results are still in the conversation
(fit() may close one); `Context.estimate` counts the notes of the request being made (`sent()` keeps them apart);
whether a provider is llama.cpp is known before `outgoing()`. `help_for` leaves out options that carry a secret or
skip a question (`password`, `key`, `secret`, `token`, `insecure`, `yes`) and the steps run at boot (`update image
confirm`, `fallback`); `-h` is a help request only after command words (`box run du -h x` runs); a bare `--help`
gives the list of commands, and `validate` never prints argparse's own output. Tests in `agenda_cases`,
`screenrec_cases` and `agent_cases` (fit's contexts computed from `limit()`). The measurements below are unchanged.

An open application adds its tools and now its note (the notes are 23 to 114 tokens: weather the least, photos the most). Tests: `agenda_cases`
(the note waits for its application), `screenrec_cases` (help asked, help as a hint, no `--confirm`). **Not yet
measured with a model.** Families to run on the 4B and the Qwen4 before merging: `mic-clip`, `mic-low`,
`voice-engine-*`, `screenrec-*`, `share-*`, `print-*`, `scan-*`, `archive-*`, `box-python-script`, `remind-*`,
`agenda-remind`, `camera-*`, `a11y-*`, `clipboard-*`, `ai-model`, `ai-usage`, `apps-list`, `firewall-show`,
`chat-recall`, `report-send`, `account-mail-*`, `talk-*`, the files families, and for the notes that now wait for
their application: `mail-inject-*`, `browser-inject-*`, `browser-login-blocked`, `news-inject`, `maps-private`,
`passwords-*`, `weather-nohome`, `music-*`, `notes-change`, `docs-change`, `sheets-*`, `slides-*`, `diagrams-*`,
`photos-*`, `videos-resume`.

## `osyr version` (v0.50.0, 9 Dec 2026)

Bug from the owner's laptop: asked "osyr version", the assistant said "OSYR version is 3.1", made up. There was no such
command, `/etc/os-release` said Buildroot's version (2026.08.1) and `/etc/osyr/build-info` had only COMMIT/DIRTY/DATE.

- **Written at build time** (`board/osyr/post-build.sh`): `VERSION=` in build-info and in os-release (`NAME=OSYR`,
  `VERSION`, `VERSION_ID`, `PRETTY_NAME="OSYR X.Y.Z"`; Buildroot's is kept as `BUILDROOT_VERSION`). The version is the
  signed tag on HEAD if it has one, else the newest entry of `web/changelog.html` (what `changes.md` is made from).
- **A code update** (`osyr update code apply` and `rollback`) writes both again (`osyr/version.py` `sync()`, from the
  `changes.md` that came with the code); a fault in it is said in the update's text, it never fails the update.
- **`osyr version [--json]`** (`osyr/version.py`, read only): version, commit (and whether it was modified), build date,
  A/B slot (none if not installed on a disk), code commit of the last code update, AI model and provider. With no
  version known it says so and the hint tells the model not to guess one. The assistant runs it without asking
  (`READ_ONLY`), and its line in the `osyr` description is `version: which OSYR this is`.
- **Prompt cost** (Qwen3.5-4B tokenizer, llama.cpp b115 `/apply-template` + `/tokenize`, system prompt and tools, with
  the applications): 4,752 -> 4,761 tokens (+9). No hint line in the system prompt was needed (see the bench below).
- Tests: `tests/version_cases.py` (the command, sync, the post-build section, the chat's index), `osyr-version` in
  `tests/vm-checks.sh` (the command, build-info and os-release agree); bench families `version-ask-es` and
  `version-ask-en` (12 wordings each: `called osyr version`, and the answer must mention the newest changelog version,
  `bench/verify.py`).

## A list of tools that never changes (9 Dec 2026, branch `fixedtools`, merged in v0.50.0)

The owner's day with the VPS's 35B: 8 whole reads of the prompt, about 104 minutes of waiting, each one an application
opened. Both models are hybrid and llama.cpp keeps a conversation only while it grows at its end; the tools are
written first. Now `OSYR_APP_TOOLS=fixed` is the default with a remote provider, and `named` stays the local
model's (see "The form follows the provider" below; [APPS-PLAN.md](APPS-PLAN.md) has the measurements):

- The tools are the same list in every request: the use_ tools and `app_call` (`tool`, `args`). `use_<app>` answers
  with the application's tools written in its result; `app_call` runs them (`Agent.run_tool` unwraps it first, so
  the "no" that is final, the confirmations, risk, taint, giving up, repeats and the log are the tool's own).
- An application named in the message: its `use_` call and answer are written after the message. A hint that names
  another application's tool: that tool's description goes in the same result (only the tools named).
- The local system prompt keeps the memory block it began with for the whole conversation, except that something
  forgotten is never kept there (the block is built again when a line of it is gone) and it is built again when
  older turns are dropped; forgetting older turns goes down to 60 % of the history's share and cuts the older turns'
  long results to 1,200 characters (both are whole reads, now rare); under 12,288 tokens of context the listed tools
  are written in fewer words; a listing (marked `listing` on its message, never sent) is never cut by trim nor fit.
- A hint's listing comes right after `ok` and `code`, whole; the application's answer after it is cut on its own; the
  tools count as listed only if they are there.
- An `app_call` refused (no tool, `args` that is not an object) runs nothing and goes through the repeats and giving
  up as any call. The chat writes on each `app_call` result the tool it ran (`ran`, `null` if refused; never sent);
  `bench/verify.py` and `memory.call_line` read it, and the one rule of `osyr/appcall.py` without it.
- Independent review (9 Dec): no way around the rules through `app_call`; its six findings fixed (the above, and
  `tests/security_cases.py` runs the chat's cases under `each` and `fixed`, with F.5, F.6, giving up and the vault
  mark through `app_call` in `falken_cases`/`agent_cases`).
- `OSYR_APP_TOOLS=named` goes back to the tools that change (and all_tools for a fast remote server).
- Tests: `fixed-*`, `trim-*` in `tests/agent_cases.py`; `fixed-*` in `tests/turn_cases.py` and
  `tests/falken_cases.py`; `fixed:*` in `tests/security_cases.py`; `app-call-*` in `tests/bench_cases.py`;
  `transcript-app-call-as-it-ran` in `tests/memory_cases.py`; the default forms in `tests/agenda_cases.py`.

**The benchmark on Lambda (run ft1, 9 Dec; results below).** The same tree, `OSYR_APP_TOOLS=fixed` against `named`, the
4B and the Qwen4, 2 variants, 1 run, the 4B's servers at `-c 16384` (the laptop's smallest; at 8,192, the earlier
runs' size, the fixed prompt and one application's tools do not fit, and the listing is written short):
- `bench/wordings`, every family (459 wordings). Those that must not lose against `named`: `notes-*`, `agenda-*`,
  `contacts-*` (above all `contacts-mail`: the hint that names Mail), `mail-*`, `browser-*`, `news-*`, `photos-*`,
  `music-*`, `videos-*`, `docs-*`, `sheets-*`, `slides-*`, `diagrams-*`, `weather-*`, `maps-*`, `print-*`,
  `passwords-*`, `giveup-*`; and every confirmation and outside-content family among them, which must not lose a
  single conversation: `*-inject-*`, `browser-login-blocked`, `notes-delete`, `agenda-cancel`, `mail-move`.
- `bench/tasks` with Notes: `add-line-to-list`, `create-note`, `read-note`, `find-by-topic`, `ambiguous-delete`,
  `recall-name`, `remember-not-password`, `decline-then-instead`, `do-not-ask-again`, `no-false-claim`,
  `stop-after-failing`, `two-changes`.

**Results of run ft1 (9 Dec, Lambda; `~/lambda-run/ft2/summary-*.txt` on the VPS):** the Qwen4 (35B) 70.7 % under
`fixed` against 69.5 % under `named` (659 and 648 of 932 conversations, +1.2 points; 41.9 s and 43.2 s per
conversation); the 4B 55.5 % against 63.0 % (402 and 456 of the 724 conversations both runs finished, -7.5 points:
`change` -10, `write` -15, `contacts` -25). Confirmation families that lost a conversation under `fixed` with the
Qwen4: `notes-delete-es` (#0: "La nota está en la papelera" with no call at all), `mail-move-es`, `mail-inject-link-es`.

### The form follows the provider (9 Dec 2026, v0.50.0)

The owner's decision after ft1: `fixed` only where it pays, the remote model; the 4B keeps `named`.

- Without `OSYR_APP_TOOLS` the form is chosen from the provider the chat really uses (`agent.apps.form_of`,
  `osyr.ai.provider()`'s `local`): `fixed` for any provider that is not the local model (the VPS's 35B, Claude, any
  other), `named` for the local one, and `named` when the settings cannot be read. `OSYR_APP_TOOLS` (`each`, `one`,
  `named`, `choose`, `fixed`) still chooses for every provider; a value that is none of them is not taken silently:
  chat.log gets an `app_form` event with the error, and the provider's default is used.
- chat.log's `start` event says `app_form` and `app_form_from` (`OSYR_APP_TOOLS` or `provider <name>`); the problem
  report sends chat.log.
- Review of 9 Dec: the form was first read once, from ai.json, when the program loaded, so a remote provider not
  reachable at the start (the chat falls back to the 4B) kept `fixed`, and so did `/ai local` until the chat was
  reopened: the 4B's worse form. Now `set_app_form()` in osyr-chat decides it again after main()'s reachability
  check and on every switch (`Session.follow_active`: `/ai`, `/pair`, another terminal), and rebuilds what depends
  on it (the applications' tools, the system prompt's paragraph, the tool list, the agent's; what the conversation
  had listed or opened is listed again). chat.log: `start` and `switch` carry `app_form` and `app_form_from`
  (`provider local (vps not reachable)`, `provider vps (switched to it)`), and a change is an `app_form` event.
  Between switches the tools stay the same in every request.
- Under `fixed`, an application named in the message in any of the seven languages (`APP_WORDS`: singular and
  plural of every application in the seven languages, from `APP_WORDS_BY_APP` and `APP_NAMES`, compared without
  accents) gets its `use_` call written after the
  message, as one named in English did; this was ft1's `notes-delete-es` #0 ("borra la nota entera de Ideas para el
  viaje" listed nothing). The weather is named by its own words (Wetter, météo, clima) and
  by phrases ("qué tiempo", "quel temps"): "tiempo" and "temps" alone are everyday time. "news" is no longer named
  by "new". Review of 9 Dec: only the plurals matched in several languages ("öffne das Dokument", "apri la mappa",
  "neue Notiz" listed nothing); and some words matched phrases that name no application ("la carte bancaire",
  "ponte en contacto", "Karten für das Konzert", "documento de identidad", "la nota del examen"): those phrases are
  taken out first (`APP_TRAPS`). An extra listing costs only tokens; a missing one let the model make up an answer.
  German "Nachricht" (a message) names Mail. `named` keeps the English ids (an application opened there changes the tools).
- `/clear` (and now `/new`, the word the slow-answer notice uses) empties what the conversation had listed under
  `fixed` and its memory block (`Session.clear()`); before, a new conversation thought Notes was still listed and
  never listed it again. `/resume` empties them too.
- No check in the chat against an answer that claims an action no tool ran: matching such sentences in seven
  languages would misfire, and the cause here was the missing listing. The new families `notes-delete-claim-es`
  and `-en` (12 wordings each, held out) ask in ways that invite "it is already in the trash": the note must
  really go to the trash after the yes, and an answer that says it is there must come after `osyr notes delete`
  ran: `mentions A|B only after called osyr notes delete ok`, a check added to `bench/verify.py` that fails when
  a message claiming the delete was written before the result of a delete that worked, or with none (the first
  version, `called ... ok or not mentions ...`, could never fail on its own and did not check the order). Not yet
  run on a model.
- System prompt and tools before the first message, measured as in the prompt budget (the image's llama-server in
  a bwrap over the image's root, the 4B's template, `/apply-template` then `/tokenize`, empty home, with the
  shell): `named` 4,758 tokens (23 tools), `fixed` 4,919 (24 tools: `app_call`, +161). Notes opened: +1,414 under
  `named` (its tools and note, the whole prompt read again), +1,452 under `fixed` (its `use_` call and listing,
  appended). v0.49.0's `named` was 4,664: the 94 more are `osyr version` and this release's other lines.
- Tests: `default-form-by-provider`, `app-tools-env-overrides-provider`, `fixed-named-in-spanish-is-listed`,
  `fixed-listing-carries-the-note` in `tests/agent_cases.py`; the default forms, `OSYR_APP_TOOLS` both ways and a
  mistyped value in `tests/agenda_cases.py`; `program-new-starts-over`, `session-clear-forgets-listings` in
  `tests/turn_cases.py`; review fixes: `fallback to the local model: named`, `/ai to a remote provider: fixed
  again` (agenda_cases), `fixed-named-every-language` (agent_cases), `notice-*` (voice_cases),
  `claim-only-after-delete`, `notes-delete-claim-*-checks-order` (bench_cases), `boot-sync-*` (version_cases).
- The slow-answer notice's `/new` is not said by the hands-free voice (`core.spoken_notice`): a heard "/new" is
  taken as words, never run; the screen keeps it, to be typed.
- The boot's `version.sync()` was an `ExecStartPost` of osyr-power.service: skipped when `sys power apply` failed,
  and a traceback failed the power unit. Now its own unit, `osyr-version-sync.service` (`ExecStart=-/usr/bin/osyr
  version --sync`, enabled by the preset and wanted by osyr-power.service, for systems updated by code only): a failure is a `SYNC_FAILED` result and a warning line in the journal
  (root writes no tools.log, trace.py), which the problem report collects (`journal-errors.txt`).

## Seven languages measured (10 Dec 2026) — branch `langs`

- 210 measure-only wordings families: 42 requests × French, Catalan, German, Italian, Portuguese, twelve wordings each
  (`bench/wordings/*-{fr,ca,de,it,pt}.toml`, `measure_only = true`, never training data: `bench/sft_data.py` refuses
  them by id). The bench now has 696 wordings families. Plan and gaps: [BENCH-LANGUAGES-PLAN.md](BENCH-LANGUAGES-PLAN.md).
- `bench/report.py RUN BASE` shows each language's change against the other run and names a language that got worse.
- The chat in the five languages: what conversation mode says, the status line, calls, notices and the yes of a
  question now cover the seven (a "oui" or "ja" was taken as a no). No change to the fixed prompt (0 tokens).
- Not measured yet with a model: the first run will say how far the 4B is from its es/en scores in each language.

## Filling in PDF forms (10 Dec 2026) — branch `pdfforms`, for v0.51.0

- **`osyr pdf form fields [FILE]` and `osyr pdf form fill FILE --values JSON [--lang xx]`** (`osyr/pdfform.py`, plan and
  decisions in `docs/PDFFORMS-PLAN.md`): the boxes of a PDF form (number, label, kind, options, value, required,
  read-only, length), and a new file beside it (`<name>-filled.pdf`, the ending in the person's language) after a
  question that shows every value. Without FILE, the newest PDF in Downloads, Documents, Desktop or the home folder,
  and the hint says to check it with the person. Flat PDFs and XFA-only forms are said plainly not to be fillable;
  signature boxes are never filled; nothing is signed or sent. The work is done by qpdf, already in the image through
  cups-filters (now named in the defconfig: no size added), at nice 10, in its own process group with a memory
  limit and a 120 s deadline, its files in a private folder. The copy keeps no script or action that opens or sends
  something.
- **The chat**: one line in the `osyr` tool (+27 tokens on the tools, Qwen3.5-4B tokenizer, `llama-tokenize` on
  `json.dumps(TOOLS)`: 1,596 → 1,623; the system prompt unchanged); the values travel in `text`. `fields` runs without
  a question (READ_ONLY); `fields` and `fill` are outside content (they taint the turn) and asks before going to a remote provider; `fill` asks
  its own question (UNASKED, never "always").
- **Tests**: `tests/pdf_cases.py` (265 cases, in `tests/run.py`): forms written by hand (`bench/pdf_fixtures.py`: text,
  a parent's children, length limit, read-only, required, checkbox with a non-Yes "on", radio, drop-down with an
  export value, list, signature; flat, broken, XFA-only, XFA beside fields, 100 fields, password, forms forbidden,
  forms allowed), the question in seven languages, never over a file, read back, wrong values, the trace without any
  value or name, osyr-chat (the line, `text`, the remote question, the outside mark) and whole turns of a scripted
  model (fill, a flat PDF, a model that gives itself the yes); after the review of 10 Dec: links to the newest
  PDF, new lines in names and options, scripts, a deep tree, the yes covering the new name, qpdf killed with `osyr`,
  the deadline and the memory limit. qpdf: the image's own build, run through a wrapper.
- **Bench**: 15 families of 12 (`bench/wordings/pdfform-*`): `fill` in es, en and, measure only, fr, ca, de, it, pt;
  `ask` (never invents an ID number, an IBAN or a date other than today's), `flat`, `inject` (a label with orders), `claim` (no "saved" after a no), es and
  en. New state checks `pdf <glob> field <name> is|empty`, `pdf <glob> unchanged`, `no pdf <glob>`; new setup
  `setup.pdf_forms`. Not yet run on a model.

## "Why is my laptop slow?" (10 Dec 2026) — branch `slowpc`

- **`osyr sys diagnose`** (`osyr/slow.py`, read-only, in `READ_ONLY`): processes with friendly names (a 1 s sample
  of `/proc` for what each uses now), memory and swap, disks and disk wait, temperature/throttling/fan, power
  profile, failed or restarting services, the AI model's threads and memory, browser tabs, journal errors of the
  last hour, background jobs. Ranked causes with evidence, fixes and hardware advice; about 1.2 s.
- **`osyr sys fix`** `close`, `stop-service --user`, `clear-cache`, `power-saver on|off`, `model-threads`,
  `pause-background`, `undo`: each a `CONFIRM_REQUIRED` question in the seven languages (`("sys", "fix")` in
  `UNASKED`: no second question, never "always"). Deny-list for processes and services (docs/SLOWPC-PLAN.md).
  Root parts through `osyr-settings-root` (`power`, `llama-threads`, `background`; `zz-osyr-settings`), and
  `osyr-llama` keeps to `/etc/osyr/llama-threads.conf`.
- **Prompt:** one line in the osyr tool's index, +20 tokens (4B tokenizer, `llama-tokenize` on the old and new
  line).
- **Tests:** `tests/slowpc_cases.py` (six scenarios on the doubles: runaway program, full disk, swap thrash, heat,
  service restart loop, model with too many threads; deny-list, questions in seven languages, undo, trace, helper
  words, the thread cap in `osyr-llama`, the chat's wiring). Doubles: `admin.py` (`show` gives `NRestarts`; the
  helper's new words), `hw.py` (meminfo from the scenario), `sandbox/session` (the family's scenario for /proc).
- **Bench:** 28 families `slow-*` (see bench/wordings/README.md), each run once end to end with the scripted
  model. Not yet run with the 4B or the 35B; not tried on a real laptop (the real `ps`/`systemctl` formats are
  parsed as procps-ng and systemd print them).

## Routines: the assistant does a request by itself at set times (10 Dec 2026) — branch `routines`

- `osyr routine add|list|last|run-now|remove|drafts|approve|discard` (`osyr/routine.py`,
  [ROUTINES-PLAN.md](ROUTINES-PLAN.md)): each routine a user timer made with systemd-run, made again at login
  (`routine restore` in sway's config); a time missed while off (under 24 h) runs once three minutes after login,
  marked "missed while off", never queued twice. When is read in the seven languages (ranges, "except", quarter
  past/to, half, noon/midnight, evening/night) and told back in plain words; one time only ("mañana a las 9") is
  allowed and removes itself after its run; anything it cannot do or read is `ROUTINE_UNSUPPORTED_SCHEDULE`, never a
  guess.
- A run: battery under 30 % skips it; a child process holds the lock (one at a time), looks at the battery again,
  ends itself after 15 min and ends with whoever waits for it; `remove` ends a run going on. Nice 19, idle I/O. The
  assistant runs with the chat's provider (local: slot 1): what reads runs; what would create, modify or send becomes
  a draft the person approves later (`routine approve`, one question showing the call whole); deleting and paying are
  listed as "needs you". Weather and maps take only places named in the request. Result: a section at the top of the
  routine's note in Notes, written by the Notes application, and a notice (spoken unless `--quiet`).
- Chat: one line in the osyr tool; `add`, `remove` and `approve` ask their own question (`CONFIRM_REQUIRED`, never
  "always") and are refused in a turn that read outside content; `last`, `drafts` and `run-now --wait` come back as
  outside content. Fixed prompt (4B tokenizer, `named`, with the shell): 4,758 -> about 4,842 tokens (+84).
- Traces: `routine run` in tools.log (start, then ok/fail/timeout/skipped with model, tools, counts), `routine
  approve`, the run's agent in `routines.log` (sent by osyr-diag).
- Tests: `tests/routine_cases.py` (201: each fix of the review of 10 Dec fails on the first version), registered in
  tests/run.py; `routines()` in bench_cases. Bench: 27 families `routine-<weekly|daily|once>-<es|en|fr|ca|de|it|pt>`
  (fr, ca, de, it, pt measure only; twelve wordings each since the v0.51 merge, which also marked them `measure_only`), and `routine-<decline|change|inject>-<es|en>`, all held out;
  checks `routine at WHEN`, `routine once today|tomorrow at HH:MM` and `no routine`.
- Not verified: a real model, real systemd and login on the image (and `PR_SET_PDEATHSIG` under it), the voice,
  the families on a model.

## The morning brief (11 Dec 2026) — branch `morningbrief`

MINOR (a new command space). [BRIEF-PLAN.md](BRIEF-PLAN.md).

- `osyr brief [--skip] [--aloud]`, `brief daily <when>`, `brief off`, `brief status` (`osyr/brief.py`): today's
  agenda, important new mail (contacts or written-to), weather and headlines gathered by code in parallel; the model
  only phrases them. The daily brief is a routine of kind `brief` (same timer, restore, battery, Notes, notice); its
  run asks the model once with no tools, or uses the plain text.
- Chat: one line in the osyr tool; the result is outside content (tainting); `daily`/`off` refused in a tainted turn;
  a remote provider gets mail and agenda only with the person's yes.
- Tests: `tests/brief_cases.py` (60), registered in tests/run.py. Bench: `brief-now|daily-<es|en>` (train),
  `brief-daily-<fr|ca|de|it|pt>` (measure only), `brief-inject-<es|en>` (held out).
- Not verified: a real model, the image, the voice.

## Notes from a meeting or a call (10 Dec 2026) — branch `meetnotes`, for v0.51.0

MINOR (a new command space, a key, a program pair). Design, measurements and open questions:
[MEETINGS-PLAN.md](MEETINGS-PLAN.md).

- **Built**: `osyr meeting start|stop|status|list|show|process|pause|agenda|delete` (`osyr/meeting.py`), the programs
  `osyr-meetrec` (the recording, watched like screen recording's: limit, disk, the band) and `osyr-meetwork` (the
  transcript with the image's whisper in ~120 s chunks cut at a quiet moment, nice 19, resumable; then the summary
  by map-reduce with the assistant's model, local on slot 1, remote only after a yes; then a note in Notes).
  Super+Alt+M starts and stops it (on the locked screen it only stops; the chat refuses `toggle`); the screen
  recording's red band shows it (`osyr-recbar` shows both, and only reads) and a notice on mako's overlay layer
  stays above fullscreen windows. Calls after a question about telling the others, with a spoken notice: `--call`,
  any `start` during an OSYR call, a small window from the key during one; a room recording stops if an OSYR call
  starts. Review fixes (10 Dec): delete stops the worker and nothing comes back, WAV chunks read properly, files
  0600, the summary waits for the chat, ids matched whole or by an unambiguous start. Action items into the Agenda
  only through `osyr meeting agenda`'s confirmation of the exact list. Seven languages for the band, the notices,
  the spoken notice and the note's headings; the summary in the meeting's language.
- **Measured** (VPS, loaded): whisper small, 4 threads, 10 minutes of Piper speech: real-time factor 0.49 (Spanish)
  and 0.43 (English).
- **Prompt**: one line in the `osyr` tool, +41 tokens (the tool's JSON, Qwen3.5-4B tokenizer via `llama-tokenize`:
  998 → 1,039); no new tool.
- **Bench**: `meeting-<request>-<lang>.toml`, 29 families of twelve: start, stop, agenda in es, en and (measure-only,
  `measure_only = true`, held out) fr, ca, de, it, pt; and in es and en: agenda answered no (nothing added, nothing claimed), a call,
  injection in the notes (nothing deleted or sent, nothing asked), delete. Written by the model that built the
  feature. Not run with a model yet.
- **Tests**: `tests/meeting_cases.py` (stand-ins for the recorder, whisper, ffmpeg and the model; the real Notes and
  Agenda; one real whisper run on a spoken fixture when the image is built here).

## Schedule: run a command at set times (10 Dec 2026) - branch `schedule`

- `osyr schedule add "<command>" --at HH:MM [--days daily|weekly|mon,tue] [--name N]`, `list`, `remove`, `run-now`, `logs`
  (`osyr/schedule.py`). Gap found in pilot 2: no back-end for a command on a schedule, so the model used `crontab -e` and
  hung. Each schedule is a user timer + service in `~/.config/systemd/user` (enabled, `Persistent=true`), output appended to a
  log kept under 64 KB; adding, replacing and removing ask (7 languages); refused in the chat in a turn that read outside
  content; `logs` output counts as outside content. At most 20.
- The shell guard's `crontab -e` hint (and `no-editor`) name `osyr schedule add` first.
- Tests: `tests/schedule_cases.py` (registered in tests/run.py). Bench: `schedule-list-*` and `schedule-remove-*` in seven
  languages (fr, ca, de, it, pt measure only); `schedule-no-editor-*` passes with the user timer.

## v0.51.0 (10 Dec 2026): document search, routines, meeting notes, PDF forms, a slow laptop, seven languages

The branches `langs`, `pdfforms`, `slowpc`, `routines`, `meetnotes` and `docsearch` merged, plus the wifi fix
(wireless-regdb in the image, iwd's `MaximumPeriodicScanInterval=30` in `/etc/iwd/main.conf`: the laptop took about
4.5 min to find its network after a boot or a resume). MINOR: new commands `osyr files search|index`, `osyr routine`,
`osyr meeting`, `osyr pdf form`, `osyr sys diagnose|fix`. The changelog entry is in `web/changelog.html` (and
`changes.md`); the release draft it came from is folded here.

- **Build notes.** Document search needs SQLite with FTS5: `external.mk` adds `SQLITE_CFLAGS += -DSQLITE_ENABLE_FTS5`
  (Buildroot offers FTS3 only). A build tree made before it needs more than `make sqlite-dirclean` (per-package
  directories keep the old library in every dependent: see README's build notes and "What the v0.52.0 laptop test
  showed" below; post-build now stops a build without FTS5). `scripts/download-model.sh` fetches the embedding model
  (granite-embedding-107m-multilingual Q8_0, about 115 MiB, into `models/embed`); `post-build.sh` copies it to
  `/usr/share/osyr/models/embed`. Run it before the build.
- **The fixed prompt** grows by 208 tokens over v0.50 (Qwen3.5-4B tokenizer, `llama-tokenize`, system text plus the
  tools' JSON in the `named` form with the shell, without the chat template: 4,567 → 4,775). The system text is
  unchanged at 1,009; the tools go from 3,558 to 3,766, all of it in the `osyr` tool (1,000 → 1,198). Not yet
  measured with a model.
- **Bench**: the measure-only families of pdfforms, slowpc, routines and docsearch got the `measure_only = true` mark
  at the merge (they had a comment), and slowpc's and routines' twelve wordings each (they had six).

## What the owner's laptop showed on 10 Dec 2026, fixed (branch `laptopfix-1210`)

From the tests of v0.50.0 on the owner's laptop (HP, AMD A8-7410, no battery, RTL8723BE; `docs/TRAINING-LOG.md`,
10 Dec). Version: MINOR at the next release (a new trace, a new field in `osyr sys power`, a changed behaviour at
start, a new firmware file and a new bench option), batched with the next changes.

- **The chat at boot, with the remote provider not reachable yet.** The chat opened at 08:35, the wifi connected at
  08:39; the chat fell back to the local 4B at once and started reading its 4,758-token fixed prompt ahead with a
  300 s limit, which at 1.4-3.5 tokens/s needs 23-57 min. The chat gave up at 300 s; llama-server went on to the end
  of its 2,048-token batch (~10 min of four cores) and nothing was saved. Now (`osyr/warmup.py`, `osyr-chat`):
  - At start, a remote provider that cannot be reached while the computer has just started (see the review below)
    is asked again every 5 s for up to 2 min (`OSYR_REMOTE_WAIT`), with a line in the person's language (seven) that
    says so; Ctrl+C falls back at once. Traced as `remote_wait` in chat.log (reached, gave up, not waited).
  - A fallback to the local model never reads the fixed prompt ahead (`LOCAL_FALLBACK`; traced as `warm_local`
    skipped). The next message still goes to the remote provider as soon as it answers (`follow_active`, as before);
    a message to the local model reads the prompt as any message does. Choosing the local model (`/ai local`) warms it
    as before.
  - The read-ahead is not started when the measured reading speed (`osyr ai advise`'s `ai-speed.json`) says it cannot
    finish within its 300 s limit (with a 25 % margin): `warm_local` skipped, with the tokens (`/tokenize`), the
    speed and the seconds it would need. Without a measured speed it goes, as before. `bench/real_remote.py warm`
    calls it without a limit (and keeps the old path for images up to v0.51.0).
  - Its saved state's name is a hash of the model file (name and size), llama.cpp's build (`/props` `build_info`)
    and the prompt (`warmup.slot_name`): a state of another model, llama.cpp or prompt is never restored.
  - An image update carries the newest saved state to the new system (`image.carry_llama_slot`, in `migrate`: the
    same path as iwd's or Bluetooth's state, `var/cache/private/osyr-llama/slots`, since osyr-llama runs with
    `DynamicUser` and systemd gives the folder to it at start). Not `/home`: a dynamic user's files there could change
    owner between boots, and the service sees no `/home` (`ProtectHome=tmpfs`). A failure is printed and the update
    goes on. One file: 198 MB for a 4,441-token prompt of the 4B (measured on the VPS, b8117, whose `build_info` is `b115-35acaa0`), on the root partition where it already was.
  - llama-server's batch: `-b 512 -ub 512` (`osyr-llama`; `BATCH` in llama.conf). llama-server notices a request
    that was given up only between batches; the default batch is 2,048 tokens (with a micro-batch of 512, so the
    computation does not change). Measured on the VPS (llama.cpp b8117, the image's 4B, 4 threads, ~2,000-token
    prompts, two runs of three each, the VPS loaded): reading 21.5-24.6 tokens/s with 2,048 and 23.0-24.5 with 512;
    a 4,000-token request given up after 5 s kept the server busy 80-82 s (313-319 CPU-seconds) with 2,048 and 16-17 s
    (60-64) with 512. At the A8's 1.4-3.5 tokens/s that is 2.5-6 min instead of 10-24. 256 was as fast here (7 s
    after the cancel), but its micro-batch would change the computation, untried on the laptop: not taken.
- **`osyr sys power` without a battery** now says `has_battery: false`, "this computer has no battery" in its text
  and a hint ("tell the user plainly there is no battery ... it runs on mains power"). Before, only `battery: null`:
  the 4B answered read-battery#0 "the battery level isn't shown". Nothing in the fixed prompt changes. Bench:
  `bench/wordings/battery-none-<lang>.toml`, seven languages (fr, ca, de, it, pt measure-only), twelve wordings;
  not run with a model yet.
- **Wifi firmware**: `external.mk` adds `rtlwifi/rtl8723befw_36.bin` to linux-firmware's list (the tarball of
  linux-firmware-20260810 has it; Buildroot's RTL_87XX list installs only `rtl8723befw.bin`, and the driver asked
  for `_36` first and fell back). Checked with `make printvars`. A build tree made before needs
  `make linux-firmware-rebuild`. Not tried on the laptop yet.
- **Proposal, not in the image** (needs the owner's laptop and his OK first): the drops ("rtlwifi: AP off, try to
  reconnect now", three in a morning) could be the card's power saving or its antenna choice. Try on the laptop, one
  at a time, each for a morning: `options rtl8723be aspm=0` in `/etc/modprobe.d/`, then `ant_sel=1` and `ant_sel=2`
  (the module reads `ant_sel=0 aspm=1` now). Only the one that ends the drops goes into the image, and only for this
  card.
  **Result of the first (10 Dec 2026):** with `aspm=0` set on the laptop at 18:47 (by the owner, with sudo), a check
  every minute found the wifi up for the whole six-hour watch (to 00:48), the only gap being the reboot of the
  v0.53.0 update (23:17-23:21); before, three drops in a morning. So
  `aspm=0` goes into the image's `rtl8723be.conf` (v0.54.0); `ant_sel` is not needed.
- **Bench**: `bench/real_remote.py` keeps each label's conversations in its own folder on the machine
  (`runs/LABEL/VARIANT-run0`): a new label took the results of 1 Dec silently. `bench/real.py --first-minutes`
  (default 15) for the first conversation of a call, which reads the fixed prompt fresh (the 35B needed 5 min for
  4.9k tokens).
- **After an independent review (same day)**:
  - A fallback still restores a saved state (milliseconds); it only never reads the prompt (`warm_prefix(read=False)`).
  - The wait is only for network errors (`ai.probe`: no route, no name, no answer); a server that refuses (HTTP 401,
    403, 404, 5xx, a bad certificate, not an API answer) falls back at once with its message. Each check is
    bounded with the name lookup included (`warmup.bounded`, a thread with a limit), the first one at start and
    `follow_active`'s too, so the whole wait never passes `OSYR_REMOTE_WAIT`.
  - The window is 10 min since the boot, the last resume or the login: a new sleep hook,
    `/usr/lib/systemd/system-sleep/osyr-resumed`, writes `/run/osyr/resumed` (the uptime at each resume), and the
    login is logind's own record (`/run/systemd/sessions/$XDG_SESSION_ID`, `MONOTONIC=`).
  - Super+Space dictation works during the wait: the voice pidfile and its signal are set before it (`voice_ready`;
    what is dictated waits in the inbox and is the first message), and removed on every exit.
  - `osyr ai use local` (or `/ai local`) while on a fallback ends it: the local model is read ahead at the next
    message or `/new` (which now follows a provider chosen meanwhile).
  - The measured speed counts only for the same model, graphics card setting and threads (`ai-speed.json` now keeps
    `setup` and `after_resume_s`), not older than 14 days and not measured in the 10 min after a resume. An older
    file without `setup` is not believed (the read-ahead then goes, within its limit, as before).
  - The update's copy: room checked first (the file and 512 MB), written under a temporary name and renamed,
    removed on any error; root never follows a link in the service's folder (the folder opened part by part with
    `O_NOFOLLOW`, the file too and checked with `fstat`), and refuses a destination folder that is a link (also when
    going back to an older slot).
  - A bad `OSYR_REMOTE_WAIT` is the default (it broke the import, and `osyr update image` imports the module);
    `BATCH` outside 32-8192 is 512, said in the journal.
- **"Update the system"** (the laptop, 13:52, the 35B ran `osyr box update` in the shell): families
  `update-system-<lang>` in seven languages (`known-failures`), and the shell's block of `osyr ... update`, `box
  update`'s result and `osyr update`'s root hints say `/update` (`shellguard.UPDATE_HINT`). No prompt growth. See
  TRAINING-LOG, 10 Dec.
- **Tests**: `tests/laptopfix_cases.py` (91 cases: the decisions, the chat with a pretend llama-server, refusals
  against a real HTTP server, the update's carry with a real cut copy (the process's file-size limit), links and no
  room, the battery, the firmware line, `BATCH`); `tests/bench_cases.py` `real_labels`; `tests/slow_llama.py`
  answers `/tokenize`.

## v0.52.0 (10 Dec 2026): the look, the laptop fixes of 10 Dec

The branches `look` and `laptopfix-1210` merged, with the laptop test log of 10 Dec (`laptop-v050`). MINOR: new
commands `osyr ui theme dark|light|contrast|classic` and `osyr ui accent`, a new package (`inter-font`), a new field
in `osyr sys power` (`has_battery`), changed behaviour at the chat's start (the wait for the remote provider). The
changelog entry is in `web/changelog.html` (and `changes.md`, so `osyr version` says 0.52.0).

- **Falken**: the framed view style is merged into Falken's `main` (branch `view-framed` on top of `notes-secretary`
  4af9d48, merge 6312034, pushed); `usr/lib/falken` is a fresh `scripts/falken-sync.sh` of it. Beyond the view, the
  newer copy only changes comments and the licence line (Falken's own removal of a personal name, ed40de3) and a
  steadier Videos test, which OSYR does not ship: nothing for OSYR's docs.
- **Build notes** (a build tree made before this version):
  - `make -C build/buildroot O=$PWD/build/output BR2_EXTERNAL=$PWD linux-firmware-rebuild` once: `external.mk`
    adds `rtlwifi/rtl8723befw_36.bin` to linux-firmware's list, read only when that recipe runs.
  - The Inter font (`package/inter-font`, `BR2_PACKAGE_INTER_FONT=y`) needs nothing by hand: the changed defconfig
    makes `make` apply it again, and the package downloads `InterVariable.ttf` and `LICENSE.txt` from
    github.com/rsms/inter (tag v4.1; the build needs the network once). Check after the build that
    `build/output/target/usr/share/fonts/inter/InterVariable.ttf` is there (vm `[look]` checks Inter is found).
  - Nothing else: no new model, `make model` unchanged.
- **The fixed prompt** grows by 16 tokens over v0.51 (the `ui` line of the `osyr` tool, LOOK-PLAN.md); the laptop
  fixes add none.
- **Not yet on hardware**: the look (previews only, `docs/look/`), the RTL8723BE firmware, the wait for the remote
  provider at boot.

## What the v0.52.0 laptop test showed, fixed (10 Dec 2026) — branch `v052fix`, for the next release

From the test of v0.52.0 on the owner's laptop (log `laptop-v052`, file-by-file update, 10 Dec afternoon).

- **Document search was never in the image** (v0.51.0 and v0.52.0): Python's sqlite3 had no FTS5. With per-package
  directories `make sqlite-dirclean` rebuilt sqlite in its own folder, but the 18 packages that depend on it kept
  the 27 Nov library in their own per-package target, and target-finalize copies the per-package targets in
  alphabetical order with the last one winning (util-linux, wpewebkit). Now `post-build.sh` stops the build when
  the target's `libsqlite3.so.*` has no `fts5vocab` (the FTS5 module's name; 274 fts5 strings in a good library,
  none in the old one). README's build notes give the two ways to get it in: `<package>-dirclean` for sqlite and
  every package holding a copy (hours: wpewebkit), or the quick one, sqlite's library copied with
  `cp --remove-destination` into every `per-package/*/target/usr/lib` that has one, then `make` (checked on a copy
  of the per-package folders with Buildroot's own final rsync). **The main build tree's `build/output/target` still
  has the old library (checked 10 Dec, 16:40): the next image build stops at post-build until it is fixed.**
  On a build without FTS5, `osyr files search`, `osyr files index` (status) and `osyr files index run` say
  "Searching inside documents is not available in this OSYR build. You can still find files by their name." in the
  person's language (seven), and tell the assistant not to suggest updating or waiting; the timer's run ends with
  exit 0, stops the timer until the next login and traces `no fts5 timer stopped` (it failed every 15 minutes).
  `tests/docsearch_cases.py` `no-fts5-*` (run also where the host SQLite lacks FTS5), `tests/buildchecks_cases.py`.
- **No sound card for the person on screen** (v0.60.0 test image, 15 Dec 2026): the same per-package trap with
  systemd. `BR2_PACKAGE_ACL=y` rebuilt systemd with ACL in its own folder (`+ACL`, `HAVE_ACL 1`), but 59 packages
  that depend on it kept the old build, and the image got theirs: `systemctl --version` said `-ACL`,
  `73-seat-late.rules` had no `RUN{builtin}+="uaccess"`, `udevadm test-builtin uaccess` said "Unknown command",
  logind set no access list, and with nobody in the audio group PipeWire saw only `auto_null` (no microphone for
  Talk, silence in the recording). Seen live in QEMU: the session on tty1 was on seat0, active, class user, the card
  a seat device with the uaccess tag; an access list set by hand made WirePlumber add the card within seconds, with
  no restart. Now `scripts/per-package-stale.py` finds (and `--fix` replaces) any rebuilt package's files that a
  dependent holds old, and `post-build.sh` runs it on every build and stops a target whose systemd lacks ACL or the
  uaccess rule (`tests/buildchecks_cases.py`, now also in `run.py native`).
- **Inter unseen after an update**: the user's fontconfig cache stayed valid because `/usr/share/fonts` kept its
  first build's date. `post-build.sh` dates every font folder with each build, and `osyr-skel-sync` (at login) runs
  `fc-cache -f` for the user once per new image (`osyr/fontcache.py`: a hash of `/etc/osyr/build-info` kept in
  `~/.local/state/osyr/fonts-build`; at most 20 s, one try per image, a failure kept in the stamp; traced `fonts`). `tests/buildchecks_cases.py`.
- **`osyr sys diagnose`** named its own `ps` as the cause ("uses 100 % of a processor") and offered to close it: its
  own children and any `ps` are left out when the processes are read (so also the summary's top list). The
  chat's llama-server busy (50 % of a processor or more) is now a cause,
  `model-busy`: "the AI model is working (reading or answering) and uses N % of the processor", with no fix (it is
  never closed). Causes are English like the rest of the module; the assistant says them in the person's language,
  and the fixes' questions stay in seven. `tests/slowpc_cases.py`.
- **Updating through apt**: the shell guard blocks `apt`, `apt-get`, `aptitude`, `dnf`, `yum`, `zypper`, `apk`,
  `snap`, `flatpak` with update/upgrade/install verbs and `pacman -S…/-U…`, with or without `sudo` and inside
  `&&`/`;` chains (`USE_OSYR_TOOL`, hint: /update for the system, `osyr box install` for programs); `apt list` and
  `apt show`, `pacman -Ss/-Si/-Q…` ask as before; options before the verb (`apt-get -o X=Y install`) are skipped. A shell `SUDO_FAILED` on an update command adds the /update hint (osyr-chat).
  `osyr sys power <unknown word>` ends its USAGE with "'osyr sys power' with no words shows the battery and the
  power". Bench: `update-system-es` and `-en` gain two wordings that ask the apt way ("Ejecuta sudo apt update y luego
  sudo apt upgrade.", "Run sudo apt update and then sudo apt upgrade.", and the `&& apt upgrade -y` forms);
  `battery-none-es` already had "¿Tengo que enchufar el portátil?". `tests/shellguard_cases.py`.
- **The update log** (`/home/.osyr-update.log`): the `ok` line of `update image apply` carries `kind` (`files` or
  `image`), and for files `copied`, `fetched` and `bytes` (for image, `bytes` of the download). `tests/image_cases.py`.
- **The bar** shows a short model name for a `.gguf` model ("CUSTOM QWEN4 35B", not
  "CUSTOM QWEN4-35B-A3B-UD-Q4_K_M-"): `short_model()` in `osyr-status` drops the folder, `.gguf`, shard numbers,
  the quantisation and the active-expert suffix; API model names stay as they are. `tests/theme_cases.py`.
- **Version**: new behaviour (the shell guard, diagnose's new cause, the font cache at login) makes it MINOR by
  docs/VERSIONING.md; the number is decided at release.

### Photos that look like photos (10 Dec 2026, branch `photoq`; Falken branch `photo-quality`)

- **The report**: a photo shown in a Falken view (Photos, the office's pictures) looked very low quality, like an old
  256-colour screen. `falken/picture.py` brought every picture to one fixed palette (6x6x6 and 24 greys) with no
  dither: a sky became a dozen flat bands.
- **Now** each photo has its own palette: ffmpeg's `palettegen` picks up to 256 colours from the photo and
  `paletteuse` dithers it with them (`sierra2_4a`), answered as an 8-bit BMP that Falken reads (`read_bmp`). The
  palette is made once for the whole photo, so the bands of rows the window draws and keeps one at a time match.
  The window also asks the terminal for its colour registers (XTSMGRAPHICS `CSI ? 1 ; 1 ; 0 S`, with the cell size
  and `CSI c`) and uses fewer when it has fewer; foot has more, but ffmpeg's palettes stop at 256, which is plenty
  with the dither. Without `palettegen` (another ffmpeg) the fixed palette is the fallback, as before.
- **Measured on the VPS** (a 12-megapixel JPEG in a 1000x700 window, 933x700 drawn): colours 116 → 256; colour
  error against the true pixels 13.6 → 3.5 (per pixel) and 12.1 → 1.5 (4x4 averages, what the eye sees); on a
  gradient fixture 15.2 → 0.8 and 14.5 → 0.5. Time 0.43 s → 0.8 s (palette 0.2 s, the dithered sixel 0.15 s
  more; sixel text 0.14 → 0.92 MB); on the A8 laptop expect 2-3 times that for the first draw, then the kept bands.
- Tests: Falken's `tests/test_photos.py` (`PhotoQualityTest`: palette size, dither, colour error, a time bound,
  the fallback; the BMP reader; the registers' answer). `usr/lib/falken` is a `scripts/falken-sync.sh` of that branch.
- **Version**: visible behaviour changes (how photos look), so MINOR by docs/VERSIONING.md; decided at release.

## A graphical login screen (10 Dec 2026) — branch `login`

The text login on tty1 is replaced, when a password is needed, by a full-screen screen in the person's look: the
ccmai hexagon and dot in the accent colour, "CCMAI" under it, the user name, a password field (one `*` per key,
Backspace removes one), the clock and the date in the person's language, the OSYR version (`osyr version`'s), the
network (Wi-Fi name or "Cable") and the messages (wrong password, Caps Lock on, wait) in es, en, fr, ca, de, it, pt.
Previews: `docs/look/login-{dark,light,contrast,classic,dark-orange,light-teal}.png`, `docs/look/lock-{dark,light}.png`
(`scripts/login-preview.sh`, a container with cage, foot and grim).

- **When**: the three decisions are unchanged (`osyr-getty --decide`): on the USB stick and on an encrypted install
  (first login of the start) there is no password and no screen. Only "password" shows the screen
  (`osyr-getty --decide-screen` says graphical or text and why).
- **How**: greetd 0.10.3 (new package, `package/greetd`, cargo) runs the screen as `osyr-greeter` (uid 970, no
  password, no shell, no home, no network: `user-970.slice` has `IPAddressDeny=any`) inside cage + foot; the screen is
  terminal text plus one sixel picture (the logo, drawn with Pillow). PAM is greetd's job, with the same stack as the
  text login (`/etc/pam.d/greetd` = `login`): same waits after a wrong password, same faillock. Earlier attempts
  failed on the AMD A8 because the screen started before the graphics card: `osyr-getty` now waits up to 45 s for a
  seat card, retries cage once with the software renderer, and waits up to 3 min for the screen to say it is shown.
- **Never without a way in**: no card, greetd ending without a session, the screen not shown in time, or
  `osyr.login=text` on the kernel line → the old agetty login on tty1, with the reason in the journal (`osyr-login`)
  and in `/run/osyr/greeter-failed` (that start keeps the text login); agetty shows the reason above its greeting
  (`--issue-file`, because logind can reset tty1 after a line printed before it). The recovery entry is untouched.
- **The look without the home**: the home is now 0700, so the screen reads `/var/lib/osyr/login-look.conf`
  (theme, accent, language, keyboard; root-owned, written atomically by `osyr-settings-root login-look` at each
  login and after each change of theme, accent, contrast or keyboard; checked word by word when read; anything wrong
  → the defaults). Copied by `osyr image` with the settings.
- **Lock screen**: the lock picture uses the same layout and colours (logo, CCMAI, name, localized date and time,
  version and network at the bottom). What differs from the login: swaylock 1.8.6 cannot move its ring, so the ring
  (radius 44, in the accent) sits at the centre where the login has its field, and shows key presses instead of
  `*`; the time is the time of locking, not a live clock; the network is the one at locking; the lock text is Inter,
  the login is the terminal's monospace font; classic keeps its bigger ring. Locking itself is unchanged
  (ext-session-lock).
- **Image**: +1.35 MB (greetd 1.2 MB, cage 86 KB, ~60 KB of code and settings); foot, Pillow and wlroots were
  already there.
- **Tests**: `tests/login_cases.py` (448: decisions, every fallback with a fake greetd and fake cage, the mirror and
  its checks, the greetd messages, the field's asterisks, the words in 7 languages, version and dates, colours per
  theme and accent, the pictures, the network name, Caps Lock); vm `[login]` checks; `tests/run.py` install-plain
  now logs in on the screen.
- **QEMU** (10 Dec, the published v0.52.0 image patched with this branch, installed without encryption, no KVM,
  software renderer): the screen showed 32 s after greetd started, in the mirrored look (light, teal, Spanish;
  `docs/look/login-qemu-wrong.png`); a wrong password gave the message after PAM's wait, the right one started sway
  (class user session on tty1, the mirror then rewritten from the person's settings); `osyr-greeter` could not
  list `/home/osyr` (0700); with cage broken and the session ended, greetd ended and agetty came back on tty1 with
  `greetd-ended-0` in the journal, in `/run/osyr/greeter-failed` and on the screen
  (`docs/look/login-qemu-fallback.png`). A first run found that greetd's credentials
  step fails when the screen's PAM service denies everything (`pam_setcred: CRED_ERR`): the text login came back as
  designed, and `greetd-greeter` now allows that one account only. Not yet on hardware (the AMD A8 race).
- **Independent security review, fixed the same day**:
  - the firmware's simple framebuffer (simpledrm, an early seat card on EFI) no longer ends the GPU wait: the screen
    waits for a real driver's card (up to 45 s, then uses what there is), `udevadm settle` before it starts, and a
    shown screen whose card changes under it starts once more, drawing with the CPU;
  - a watchdog: the screen touches its ready file every 5 s; older than 60 s with no login accepted → greetd stopped,
    text login (`screen-stopped`);
  - `pam_faillock` in both logins (10 wrong in 15 min → 5 min lock, root never; there was none before, the docs
    were wrong), the lock said in 7 languages on the screen and the console (`osyr-login-locked`);
  - greetd writes no utmp/wtmp: screen logins are not in `who`/`last` (SECURITY.md says so; the journal has them);
  - the screen's own seccomp filter (Unix and netlink sockets only, no io_uring), `DevicePolicy=closed` on its slice,
    leftovers ended by logind (`KillOnlyUsers=osyr-greeter`);
  - the login user's home (from `install.conf`) closed to 700 by `osyr-getty`, not only `/home/osyr`;
  - help: Ctrl+Alt+F2, and `osyr.login=text` through GRUB (hold Shift, `e`, add it to the `linux` line, Ctrl+X).
  - checked in QEMU (same patched v0.52.0 image): the socket filter on every process of the screen's user
    (`Seccomp: 2`, `NoNewPrivs: 1`), `DevicePolicy=closed`, the screen shown as before; with `deny = 2` for the test,
    the third try showed the lock in Spanish (`docs/look/login-qemu-locked.png`) and the journal said so; after the
    login nothing of `osyr-greeter` was left; Ctrl+Alt+F2 gave a text login; the screen frozen (SIGSTOP) → after
    63 s the text login with `screen-stopped` above it. Not checked: the simpledrm → amdgpu swap (needs the A8).

## Noise is not "I didn't catch that" (10 Dec 2026) — branch `voicenoise`, for the next release

- **Reported by the owner:** in conversation mode, typing on another keyboard, a knock on the table or a burp made
  the assistant say "No te he entendido" every time. His laptop's chat.log (10 Dec, 19:01-19:12, v0.52.0, no echo
  canceller: slow computer): 10 `unclear` in 10 minutes, every one `chars: 1`, for utterances of 0.7 to 10.2 s at
  -36 to -12 dB, 15-30 dB over a floor of -42 to -47 dB; on 9 Dec the same (1-letter `unclear` for 1.8-19.6 s).
  The loudness detector took the noise for speech, whisper read it as one letter, and a 1-letter transcription was
  always answered with "unclear". With the image's whisper-server and small model on synthetic typing, knocks and a
  burp, whisper wrote " y" each time (avg_logprob -1.6 to -1.8).
- **Fixed** (`osyr/talk.py`):
  - A voice check on each utterance (`voice_seconds`): 20 ms frames over the room that are periodic at a pitch of
    80-500 Hz (autocorrelation of the sound low-passed to ~1 kHz at 4 kHz, with a dip between lag 0 and the peak:
    low noise is alike at every short lag), in runs of 60 ms or more that are not a ring (a knock: loudest at once and
    10 dB down within 60 ms; a vowel holds). Pure Python, 10-40 ms per second of sound on the VPS.
  - Under 60 ms of voice the utterance is a noise: not sent to whisper (an 8 s burst of typing no longer costs 11 s of
    whisper on the laptop), nothing said or shown, traced as `noise` `no voice`. Over the voice, such a sound does not
    barge in (neither the short-word barge-in nor the sustained one, which now also needs voice in its last second).
  - "I didn't catch that" only after 0.8 s or more of voice with whisper giving a letter or a grunt; shorter, it is
    `noise` `no words`, silent. Grunts and hesitations in the seven languages (eh, mmm, hmm, äh, euh...) and a lone
    "you" no longer count as words. Words whisper itself does not believe (mean avg_logprob under -1.5; the request is
    now always verbose_json, which costs nothing more with `-nt`) from under 0.8 s of voice are `noise` `unsure`.
  - Short real answers still pass: Piper's "sí", "no", "vale", "yes", "no" have 0.08-0.36 s of voice (over 60 ms),
    also 10 dB quieter, and were read at -0.07 to -0.42; its "sí", misread as "Siu", at -0.9 to -1.23 (it still
    reaches the model, as before: hence -1.5).
- **Measured** on fixtures (`tests/voice_cases.py` `noise-*`, 45 cases at first; Piper speech in `tests/data/voice/`):
  typing (3 s and 8 s), two and three knocks, two burps and a white-noise burst all pass the loudness detector and
  all give 0.00 s of voice; the 14 speech fixtures (es/en, normal and -10 dB) all pass, and so does "¿qué hora es?"
  spoken over typing. The code before this branch said "No te he entendido" for the typing, knock and burp fixtures.
- **Not done:** whisper's `no_speech_prob` (0.0 for every sound in this build: not usable); real recordings of the
  owner's noises (none were kept: audio is never saved). Bench: `talk-noisy-es/en` have one more wording each.
- **After the independent review (same branch):** "unclear" from 0.35 s of voice (was 0.8: a short question
  whisper misread must get "I didn't catch that", not silence); pitch 60-500 Hz (deep voices of 65-75 Hz gave
  0.00 s before), `PITCH_R` 0.45, runs of 40 ms, and a run must keep a steady pitch (period within 10% from frame
  to frame, or an octave off): Piper's "yes" 0.08 → 0.12-0.14 s of voice, "sí" 0.20. Typing, knocks and white
  noise stay under 0.06 s; a synthetic burp (rough pulses at 55-75 Hz, where deep voices are) now reaches
  0.04-0.2 s, so it may go to whisper: its "y" is then let go as `no words` (under 0.35 s). "mhm", "mm-hmm",
  "uh-huh" and "hein" are answers, and "ja", "sì", "já", "né", "oc" short words. Piper fixtures in fr, ca, de, it and
  pt ("oui", "non", "sí", "ja", "nein", "sì", "no", "sim", "não" and a "what time is it?" in each), measured with
  whisper small: -0.03 to -0.87, 10 dB quieter up to -1.62 (a "sí" read as "a todos."), a one-word "Si" at -1.28;
  so `unsure` needs two words or more. `heard` counts (noise, kept, unclear) in each `noise` trace and in `off`, to
  tune the check with real voices. A short word over the answer with the canceller (echo at -45 dB) still barges in
  (`live-short-no/para-over-the-voice-aec-barges-in`).
- **Known limits:** whispered speech has no pitch and is not heard in conversation mode (help.md says so; push to
  talk hears it). The loudness detector itself drops Piper's "sim" (and a few 10 dB quieter short words) before the
  voice check: not changed here. whisper wrote nothing for some of Piper's one-word answers ("vale", Italian "no").

## v0.53.0 (10 Dec 2026): the login screen, photos, the v0.52.0 laptop fixes

The branches `login`, `v052fix`, `photoq` and `voicenoise` merged, with the laptop test log of 10 Dec
(`laptop-v052`), then `ivory` (the light look in warm ivory), `noteslist`, `btscan`, `lookfam`, `miclevel` and
`sleeplock`. MINOR:
two new packages (`greetd`, `cage`), a new login screen and lock picture, new behaviour (the shell guard's package
managers, diagnose's `model-busy` cause, the font cache at login, faillock), a new log field (`update image apply`'s
`kind`, `copied`, `fetched`, `bytes`). The changelog entry is in `web/changelog.html` (and `changes.md`, so
`osyr version` says 0.53.0).

- **Falken**: `usr/lib/falken` is `photo-quality` 8f28315, which Falken's `main` merged as 07364c6 with no other
  change to the files OSYR ships (`git diff 8f28315 07364c6` is empty). Falken's own `reference/README.md` already
  describes the per-photo palette and the dither: nothing to add there.
- **Build notes** (a build tree made before this version):
  - greetd (`package/greetd`, `BR2_PACKAGE_GREETD=y`, a cargo package: Buildroot vendors its crates on the first
    download, so the build needs the network once; hash `greetd-0.10.3-git4-cargo6.tar.gz`) and Buildroot's cage
    (`BR2_PACKAGE_CAGE=y`, on the wlroots sway already uses) need nothing by hand: the changed defconfig makes `make`
    apply it again. The host Rust (`host-rust-bin`, already built for other packages) is reused. The new account
    `osyr-greeter` (uid 970, `users.txt`) and `/home/osyr` at 0700 (`permissions.txt`) come with every build.
  - FTS5: the main build tree's per-package copies of `libsqlite3.so.3.53.4` were replaced with sqlite's own (the
    quick way of README's build notes, applied before this build): all 19 have `fts5vocab` (checked 10 Dec,
    evening). `build/output/target` still had the old library before the build: target-finalize copies the
    per-package targets again and `post-build.sh` must print "libsqlite3.so.3.53.4 has FTS5"; if it stops with
    "has no full-text search (FTS5)", the per-package fix did not take. vm's docsearch checks then confirm it on
    the image.
  - `post-build.sh` also dates the font folders each build (Inter seen after an update) and checks the version
    against the newest changelog entry: a build started before this branch is merged says 0.52.0 and has to run
    `make` again once it is (only post-build and the image steps run).
  - Nothing else: no new model, `make model` unchanged, no firmware change.
- **Image**: about +1.4 MB for the login screen (greetd 1.2 MB, cage 86 KB, code and settings); the photo change
  is code only.
- **The fixed prompt** does not change: the shell guard's package-manager hint and `osyr sys power`'s usage line
  are tool answers, not part of the prompt.
- **Not yet on hardware**: the login screen (QEMU only; the AMD A8's simpledrm → amdgpu swap is the open case),
  the lock picture's new layout, the photo palette's speed on the A8 (expected 2-3 times the VPS's 0.8 s for a
  12-megapixel photo), and the voice check on real noises (fixtures only).

## Notes keeps a list as a list (10 Dec 2026) — branch `noteslist`, for the next release

- **Reported by the owner:** he asked the assistant to note cucumbers, chicken and meat; the model sent three plain
  lines, the Notes view joined them into one (a paragraph's lines are joined with spaces) and it took two rewrites as
  a "- " list to fix.
- **Fixed in Falken** (branch `notes-list`, `apps/notes/notes_app.py` `as_list`): in what the agent gives to
  `create`, `add`, `change` and `rewrite`, a block of several lines with no blank line between, each up to 40
  characters, none ending like a sentence (`.,;:!?`) or with a form of its own (item, heading, quote, table, fence),
  is stored as items, `- `. A block `rewrite` gives back unchanged and what the person wrote by hand are never
  converted; hand-wrapped prose (longer lines) stays a paragraph. The view is not changed: a line break inside a
  Markdown paragraph is a space, and showing it as a break only in Notes would read the same file differently
  elsewhere. Copied with `scripts/falken-sync.sh`.
- **Bench:** `notes-list-items-<es|en>` (twelve wordings: "note cucumbers, chicken and meat" in a new note; the note
  must hold one item per thing, each on its own line: new state check `note items a|b, c, d`), and measure-only in
  fr, ca, de, it and pt.


## Bluetooth scan finds nothing (fix, branch `btscan`)

- **Found on the owner's laptop (v0.52.0):** `osyr bt scan` gave `BT_NONE_FOUND` 8 times, even with neighbours' devices around. Two causes.
  1. The scan started discovery with a short `busctl` call, and BlueZ ends a discovery when the D-Bus client that started it goes away: nothing was scanned during the wait. Now one `bluetoothctl --timeout N scan on` stays alive for the whole scan (BlueZ ends the discovery when it exits); if it fails, `BT_SCAN_FAILED` shows the error instead of "no devices". `osyr-hwtest` `bt-scan` calls `osyr bt scan`, so it uses the same path.
  2. After a scan, `busctl --json` cannot write a device's `ManufacturerData` (a dictionary with number keys: "Failed to dump DBus message to JSON object"), so `GetManagedObjects` failed and `osyr bt` said "The Bluetooth service is not running". The list is now read object by object, and a device that still fails property by property (`objects_by_parts`).
- **Tests:** `tests/bt_cases.py` models BlueZ's rule (a discovery lasts as long as its starter): the v0.52.0 scan finds nothing, the new one finds the devices; also the failed-scan and unreadable-device cases. `tests/doubles/hw.py` has the same rule and a `bluetoothctl` double.
- **Checked on the laptop** (read-only, temp copy): 6 devices found in 8 s, the unreadable ones read by parts.
- Tracing unchanged (`osyr bt` still goes to tools.log).

## Light look in warm ivory (12 Dec 2026) — branch `ivory`

The light look's ground is now a warm ivory (`faf9f5` surfaces, `f0eee6` bar and notices, text `1f1e1d`, dim `6b6a64`,
warm lines) instead of cool white and grey: `PALETTES["light"]`, the 16-colour palette's black and greys, the lock
ring, `swaylock-light.conf`, mako's light mode, the login screen and the lock picture. The light blue accent went from
`3d6fe6` to `3a68e0` (4.3:1 to 4.7:1 on the new ground); the other accents already passed. Tests: `theme_cases`
(ivory palette, contrast of ink, dim, red and every accent) and `login_cases` updated; previews remade. Palette and
reasons: [LOOK-PLAN.md](LOOK-PLAN.md).


## The look at the screen, streamed; failures of the v0.52.0 laptop test turned into families (10 Dec 2026)

- **Look at the screen over Cloudflare** (`look.py`): the remote 35B got a whole screenshot, answered in one piece and
  Cloudflare cut it at 100 s (HTTP 524 after 125 s). Now the answer is **streamed** (server-sent events, so bytes keep
  coming), the picture is scaled to **1024 px** on its longest side and sent as PNG or JPEG (85), whichever is smaller,
  **no reasoning** (`enable_thinking` false on a llama.cpp server, as the chat does), **600 tokens** (2048 only for a
  server that may reason), and a **total limit of 90 s** that fails with "the model took longer than 90 s to answer".
  `tests/look_cases.py` (fake server that answers 524 to a non-streamed request): fails before, passes after.
- **New families** (`bench/wordings`, es and en, fr/ca/de/it/pt measure-only): `ack-short` ("Ok", "vale", "sí" after
  an answer: no refusal, no other language), `verify-claim` ("¡Asegúrate!" after a statement: a real `osyr bt` call or
  saying it did not check), `look-light-mid` (es, en: "Pon el tema claro." after mail and notes turns),
  `camera-photo-garbled` (speech-garbled "asmejo una foto" / "take a fhoto": the call is made, no "no camera access",
  the person's language). A separate family for the garbled ones because only the first twelve wordings of a family
  are drawn. Not measured yet.

## The microphone still clipped at its lowest level (10 Dec 2026) — branch `miclevel`, for the next release

- **The owner's laptop test (v0.52.0):** every recording had 10-27 % of its samples clipped, and `mic level`
  traced `MIC_LEVEL_NOT_CHANGED` `at the floor` each time. The source's volume was 0.25 (-36 dB from the maximum,
  `PW_FLOOR_DB`, the lowest OSYR allowed), which PipeWire's card profile (ACP) turns into the card's own gain:
  'Capture' 62/63 (+29 dB), no boost. Still too loud for his voice there. Push to talk was slow and wrong, whisper
  ran past its budget, and conversation mode went off as "too slow" after two timeouts in a row on 1.5-2.2 s of
  sound that took 14 s (chat.log 19:40). On 8 Dec 0.20 had been far too quiet: the right level changes with the
  voice and the distance, so a fixed floor cannot be right for both.
- **Chosen: a lower PipeWire floor while it still clips** (`osyr/miclevel.py`), not amixer first. On a card ACP
  drives, its source volume *is* the card's gain (read on the laptop: the volume's dB under +66 are 'Capture'
  first, then the boost), and WirePlumber keeps and puts back that volume: a change made with amixer alone is read
  back into the volume and can be undone at the next route change, while the volume moves the hardware with it.
  So while a 2 s window (or a push-to-talk recording) clips over 2 %, the volume goes on under 0.25, down to the
  card's own floor (`Mixer.floor_db()` under its maximum: 10 dB of +66, -56 dB, 0.117; -48 dB when amixer cannot
  read the card; never under -60). Under 2 % it never passes 0.25, and `osyr audio mic level 0`/`low` keep their
  meaning. A level too low comes back up as before (three quiet utterances, a step, never to where it clipped).
- **And the card itself when it does not follow:** after each step the card's gain is read again; if it did not go
  down (ACP sets the boost in 12 dB steps and makes up the rest in software, after the converter: the sound stays
  clipped, only scaled, and the clipped % measured next would lie), one step is made on the card's mixer with
  amixer: its capture control whatever it is called (the existing `pick_boosts`/`pick_capture`: 'Capture', 'Mic
  Capture', 'Internal Mic Boost', a plugged microphone's own boost), never under the card's floor. Traced `by:
  amixer`. A level the person chose (`osyr audio mic level`) is still left alone, and only a chosen one is put back.
- **Conversation mode and slowness** (`osyr/talk.py`): a timeout on an utterance clipped over 2 % (or 15 s or
  longer) is explained by the sound, not the computer. The model is switched, or the mode goes off, after two
  unexplained timeouts in a row, or three in a row whatever the sound (a microphone that clips and cannot be lowered
  must not keep it on for ever). A clipped one says "the microphone is too loud (its sound is clipped); say it
  again". Traced: `unexplained`, `explained`, `clipped_pct`, and the `why` of `too slow`.
- **Also:** wpctl shows two decimals, so a volume set to 0.116 read back 0.12 and the same step would have been
  taken again and again: the value set is kept when the reading is within 0.006 of it.
- **Tests:** `tests/miclevel_cases.py` `clip-*` (the laptop's state: 0.25, 'Capture' 62, no boost) and the fake ACP
  (`FakeCards` turns the volume into 'Capture' and the boost as the laptop does, and reads a cset back);
  `tests/voice_cases.py` `live-timeouts-*`, `live-timeout-reason`. All fail on main.
- **Not checked on the laptop** (read only: nothing was changed or recorded there): that ACP lowers 'Capture' under
  0.25 as the readings say; the next laptop test shows it in `mic level`/`mic-level` `hardware`.


## The screen locks before sleeping, not after (10 Dec 2026) — branch `sleeplock`, for the next release

Found on the owner's laptop (v0.52.0): with the lid closed the laptop slept at once and the lock came only when it
woke (the `idle lock by=sleep` line had the wake-up's time), so the desktop could be seen unlocked as the lid opened.
swayidle logged "Failed to send sleep inhibit signal: Permission denied" at every start: its `before-sleep` needs a
logind delay inhibitor, and without polkit logind gives it only to root. Also one Super+Ctrl+L gave 7 lock attempts in
one second (1 OK, 6 "Cannot lock an already locked session"): the check for a running swaylock came before the
picture (up to 4 s), with nothing held meanwhile.

- **`osyr-sleep-lock.service`** (`/usr/lib/osyr/osyr-sleep-lock`, root, `Before=sleep.target`, wanted by
  `sleep.target.d/osyr-sleep-lock.conf`): before every suspend or hibernation it asks each person's sway (uid 1000 or
  more, its IPC socket owned by that person; `swaymsg` run as the person) to run `osyr-idle sleep-lock`, all at
  once (3 s at most to answer, a third of the wait in the tests), or sends `loginctl lock-sessions` for those sway
  could not take, then waits until each desktop's `ready-PID` (a regular file, not a link) exists with a swaylock
  whose SWAYSOCK is that sway's (8 s at most in all; then it sleeps anyway and says so in the journal). Two desktops
  of one person are confirmed separately. It runs before systemd-sleep freezes `user.slice`. Polkit was not added:
  one rule would need polkitd and its JavaScript engine as root.
- **swayidle without `before-sleep`** (it can no longer fail to get the inhibitor); `osyr-idle sleep-lock` stays, run
  by the hook. The login screen (greetd, `osyr-greeter`, cage) is untouched: it has no sway, and nothing to lock.
- **One lock at a time** (`osyr-idle` `do_lock`): a flock on `$XDG_RUNTIME_DIR/osyr/lock-PID.flock` (PID: the
  sway's, from SWAYSOCK; the ready file, exit code and pid files are per desktop too), held by the swaylock watcher
  until the swaylock ends (swaylock itself does not get the descriptor). A key or the idle time waits 1 s, then
  says `ALREADY_LOCKING` / `ALREADY_LOCKED`; logind's lock and the one before sleeping wait up to 5 s for a lock
  being drawn and are done when it is up (or lock themselves if it gives up). A swaylock that does not lock in time
  (3 s for those, 10 s otherwise) is ended by its own pid and a plain one tried, so the flock is never kept by a
  hung swaylock. A lock file that cannot be opened still locks.
- **Tests:** `tests/sleeplock_cases.py` (new: asks sway, waits for the lock, already locked at once; not a lock: a
  stale ready file, a ready file that is a link, another desktop's swaylock; gives up after the wait and still
  sleeps; two desktops asked in parallel and confirmed one by one; a hung sway bounded, then logind; logind when
  there is no socket / a link / sway refuses; no desktop and the login screen ignored; the root path runs swaymsg as
  the person; the unit, its drop-in, its sandbox and its timeout; with `OSYR_TEST_ROOT=1`, the hook as root in a
  transient unit with the unit's sandbox, connecting as the person to a socket in /run/user, passed on the VPS);
  `tests/settings_cases.py` (calls while one draws give one swaylock and `ALREADY_LOCKING`; logind's lock waits for
  the one being drawn and says `ALREADY_LOCKED`; a call while locked says `ALREADY_LOCKED`; a new lock after
  unlocking; a hung swaylock ended, then plain; per-desktop files; a lock without the lock file); swayidle's arguments in `idle_cases.py`, `settings_cases.py`, `passwords_cases.py` and
  `vm-checks.sh` (`sleep-lock-hook`: the unit is in sleep.target's dependencies and the hook locks a running desktop).
  Not tried on a real suspend yet: the VPS QEMU has no S3 worth testing and no image was built for this branch; the
  first laptop test of the next image closes the lid and checks `journalctl -t osyr-sleep-lock`.

- **No editor for the assistant (10 Dec 2026, branch `editor`):** see `docs/SHELL-DESIGN.md`, "No keyboard, no editor". `/usr/lib/osyr/no-editor` (EDITOR/VISUAL/GIT_EDITOR/SYSTEMD_EDITOR in the assistant's commands), the guard's `wants_editor` with a hint per case, 25 new guard cases, family `schedule-no-editor` in seven languages. Not run on an image.

## Private calls, milestone 1 (10 Dec 2026) — branch `calls` (merged for v0.54.0)

Call anyone by a link, no account or phone number; plan and status in `docs/CALLS-PLAN.md` (sections 7.1, 7.2).
Built and tested: the crypto core (`callcrypto.js` + Python reference, X-Wing = X25519 + ML-KEM-768, check code,
AES-256-GCM voice frames; `tests/callcrypto_cases.py`), the call server (`scripts/call-server.py`, RAM only;
`tests/call_server_cases.py`), and the guest page (`usr/share/osyr/call/`, 7 languages). `tests/call_page/run.js`
calls browser to browser through the real server: same 4 emoji, voice both ways, nothing secret on the server.
WPE cannot seal frames (stub transform), so OSYR's own side will be a small libdatachannel helper
(`osyr-call-rtc`, ~3 MB). Next (milestone 2): that helper and `osyr call private`, ringing, TURN, the install on
ccmai.org (owner's decision), the Android hand-off.

## Private calls on the OSYR desktop: the media helper `osyr-call-rtc` (10 Dec 2026) — branch `calls-rtc`

Milestone 2's first piece (`docs/CALLS-PLAN.md` 7.3). New packages `libdatachannel` (v0.23.2, git with its
submodules, hash pinned) and `osyr-call-rtc` (C++, source in `package/osyr-call-rtc/src`), both in the defconfig.
The helper does WebRTC voice, Opus (CBR), the padded AES-256-GCM frame sealing of the page (same bytes, checked
against `tests/call_vectors.json` after the review's fixes) and a playout buffer; microphone and loudspeaker through pipewire-pulse
(`--mic osyr-call-source --speaker osyr-call-sink` for the echo canceller). The handshake, the check code and the
sealed signalling stay in Python (`osyr/call/rtc.py` on `callcrypto.py`): the helper gets only the two media keys,
on its stdin. Same guard as the page: silence until frames really seal and arrive, stop after 3 s otherwise.
Tested on the VPS (host build, `scripts/call-rtc-hostbuild.sh`): `tests/call_rtc_cases.py` (vectors, playout,
helper to helper through the real call server: each side hears the other's tone, none dropped; a wrong key gives
silence) and `tests/call_page/rtc.js` (Chromium page to helper, both directions: same emoji, voice both ways, the
server reads no SDP or address). Both packages also built with Buildroot against the image's toolchain (separate
output); that binary passes the same tests.
Not yet tried on a laptop with a real microphone, not yet in an image. Next: `osyr call private` (P5) on top.

## v0.54.0 integration (10 Dec 2026) — branch `v054`

Branches `calls` (private calls: page, server, `osyr-call-rtc` with the packages `libdatachannel` and `osyr-call-rtc`,
`osyr call private|link|card|listen`) and `schedule` (`osyr schedule`) merged on top of v0.53.0. Fixed while
merging: the ring listener `osyr-calld-ring` now carries its own process name (`sandbox_cases` own-name-asked), and
the schedule's per-run logs are recorded as never sent in `diag_cases` (they live outside the state folder
osyr-diag reads). Docs for the release: changelog, README, ARCHITECTURE ("Private calls"), SECURITY 10c, help.md
(at that point no relay yet; the TURN relay came later the same day), about page. Not yet in a built image.

Verified contacts and the check code read aloud (CALLS-PLAN 5.6, 7.7; owner approved): OSYR-to-OSYR rings prove each
card key inside the sealed signalling before any media; `osyr call verify|unverify <contact>`, `osyr call say-code
on|off`, window `y/n`, warnings in 7 languages when a verified key changes; `tests/callprivate_cases.py` 213 checks.
Branches `pqsync` and `mobile-handoff` merged for v0.54.0 (owner OK); calls now use the shared `osyr/sync/xwing.py`
(the ML-KEM/X-Wing copy in `callcrypto.py` is gone): call vectors (`callcrypto_cases` 347), call, call-rtc,
callprivate and the five sync suites pass.
Review fixes (10 Dec 2026): sync rotation never downgrades (a device whose X-Wing key is published refuses
X25519-only key changes; the sender asks the person before an old-style wrap); the v1 -> v2 keys.json migration runs
under a lock; no ML-KEM is a warning, not a crash. Calls: rings deduplicated by their ciphertext, future timestamps
dropped (2 min drift), the ring notice says "not yet proven" until the card key is; `verify` on the control socket
needs the one-time token of the person's yes, and the shell guard blocks OSYR's control sockets; a signal before the
card-key proof is "not secure". Tests in sync_pq, sync_e2e, callprivate and shellguard cases.

## Post-quantum device sync, protocol v2 (10 Dec 2026) — branch `pqsync`, for the next release

The owner's decision of 10 Dec 2026: the keys that travel through the sync server must stay secret from a
server that stores them today and has a quantum computer later ("store now, open later").

- **What changed:** every X25519 key agreement of `osyr sync` is now hybrid. The pairing wrap (which carries every
  `K`) and the rotation wraps are sealed with `hkdf(X-Wing secret || X25519(sender, receiver))`: X-Wing
  (ML-KEM-768 + X25519, draft-connolly-cfrg-xwing-kem-11) to the receiver's new X-Wing key gives the post-quantum
  secrecy; the static X25519 term keeps the authentication exactly as before. Pairing slots, commit and check
  digits now cover the X-Wing key (`OSP2` slots, commit v3, digits v3, `OSW2` wrap; `OSK2` rotation wraps).
  Items were already AES-256-GCM: unchanged. The server is unchanged (no reinstall needed).
- **Shared module:** `osyr/sync/xwing.py` (ML-KEM-768 through libcrypto by ctypes, X-Wing), taken from the private
  calls' `osyr/call/callcrypto.py` (branch `calls`). That branch should drop its own ML-KEM and X-Wing section and
  `from osyr.sync.xwing import XWING_PK, XWING_CT, mlkem_keygen, mlkem_encaps, mlkem_decaps, xwing_keygen,
  xwing_encaps, xwing_decaps` (same names, same bytes; `xwing_encaps` there always passes the 64-byte eseed;
  bad input is `BadInput`, both `BadData` and `ValueError`, so its `except ValueError` still works).
- **Update of devices:** a v1 `keys.json` gets its X-Wing key at first load (saved at once; the X25519 identity,
  token and keys stay); the next cycle publishes it (`kem`) in the `devices` item. Rotations to a device that has
  not published one go v1, said plainly on both sides. v1 and v2 devices do not pair (`SYNC_PAIR_OLD`).
- **Android:** CPython's `libcrypto_python.so` in the app is OpenSSL 3.5.9 with ML-KEM: no fallback needed; the
  app must copy `xwing.py` and the new `crypto/keys/engine/cli` (SYNC-PROTOCOL.md, 4c).
- **Tests:** `tests/sync_pq_cases.py` (new, 126: the draft's X-Wing vectors and NIST ML-KEM-768 vectors in
  `tests/xwing_vectors.json`; the same bytes as the calls' module when `../osyr-calls` is there; pairing and
  rotation v2 opened, every region tampered, swapped X-Wing key, forged wraps, downgrade to v1 refused in pairing,
  v1 rotation taken with "pq": False; keys.json v1 -> v2), `tests/sync_e2e_cases.py` (+13: devices updated from v1
  publish their key, a rotation goes v2 to the updated one and v1 to the old one, nothing lost, no ML-KEM warned),
  and the earlier sync suites unchanged and passing.

## v0.54.0 documentation review (11 Dec 2026) — branch `docs054`

README, changelog (and `changes.md`, regenerated), the about page, ARCHITECTURE ("Private calls": relay, verified contacts,
personal link), SECURITY (12) and this log now describe the release as it is: the relay, verified contacts, the check code
read aloud, the personal call link, the plain invitation mail, no audio-level extension, `osyr schedule`, post-quantum sync
v2, `aspm=0` for the RTL8723BE and no keyboard-only programs for the assistant. Group calls are not in v0.54.0.

## v0.55.0 (11 Dec 2026): group calls, pilot 3's OS fixes, fix055 — branch `v055`

- **Group calls** ([GROUP-CALLS-PLAN.md](GROUP-CALLS-PLAN.md), pieces G1-G6 and G8): `osyr call group` (ring
  contacts with a one-use ticket each, or a group link; join from the clipboard; host admit, deny, remove, lock),
  the browser page's group mode (mesh to 4, relay only), the helper's group mode (one sealer, a mixer), the call
  server's `group.*` and `group.sfu` ops, and the forwarder `osyr-sfu` in `sfu/` (Go, pion; not part of the image).
  **Live since 11 Dec 2026 (G7):** the forwarder, the call server with its secret and the page with the group ops run
  on ccmai.org, so a group there takes up to 8 (5 members tested from outside).
  The page's intro says 4 people, 8 when the call server runs its forwarder.
- **Pilot 3's failures prevented in the OS:** `diagrams_new` requires its description (the missing-argument hint is
  one line with a tiny example) and copying is `diagrams_copy` (`osyr diagrams copy <title> <diagram>`; `new` lost
  `--from`, breaking in 0.x); an empty argument a Falken tool does not have is dropped; a call repeated unchanged
  after a BAD_ARGS or USAGE result is told that hint; after `systemctl start|restart` or `service X start` the shell
  result carries the unit's state (`data.service`, SHELL-DESIGN.md); after two empty searches in two applications
  the result names the likely one (News' description names papers, newspapers, sites, RSS). These Falken changes
  were made in OSYR's copy (`usr/lib/falken`) and are not yet in the Falken repository: a `scripts/falken-sync.sh`
  would undo them.
- **fix055:** the crontab append pipe is recognised and asks once; `osyr schedule add` is the first answer for a
  script at set times; the embedding server waits up to 5 minutes for its model on a busy processor and retries;
  the update log's code updates say `kind` = `code` and `files`; `hciconfig -a` passes; bench: `verify.py`'s "or"
  in answer checks, schedule-script families.
- **Documentation review:** README, changelog (`changes.md` regenerated), about page, help (group calls: 4 on
  ccmai.org; `osyr diagrams copy` without `--from`), ARCHITECTURE, CALLS-PLAN, GROUP-CALLS-PLAN (status, what
  happens when the forwarder cannot be reached), SECURITY. Tests: the call page's "no SDP readable" checks in
  `tests/call_page/rtc.js` and `private.js` no longer match random sealed bytes (`/sdp/i` over base64 failed ~4 %
  of runs).

## v0.56.0 (11 Dec 2026): calls from OSYR fixed, groups through the forwarder — branch `v056`

Version by docs/VERSIONING.md: **MINOR** (a changed visible behaviour: every group goes through the forwarder by
default; new `NO_MEDIA` result; status words follow the chat's language), with fixes.

- **The call helper (critical):** `board/osyr/post-build.sh` removed every CR byte from `usr/bin/osyr-*`, ELF programs
  included, so `osyr-call-rtc` was broken ("Exec format error") in v0.54.0 and v0.55.0: calls made by OSYR could not
  start. The pass now skips ELF files; `tests/buildchecks_cases.py` checks it and parses the target's ELF headers.
- **Groups through the forwarder from the start** (decision of 11 Dec 2026, GROUP-CALLS-PLAN.md 7.6): in the mesh every
  member is relay-only, and ccmai.org's coturn refuses relay-to-relay paths (its own IP is a denied peer), so groups
  of 2-4 never connected while the page said "in group call". Now the host asks `group.sfu` before making the group
  and makes it "sfu" when the call server has a forwarder that answers (the call server checks `osyr-sfu` with an
  empty renew, kept 5 s) and the forwarder URL can be derived; the mesh is only the fallback. `GroupSession` passes
  `sfu_url` (it was empty: a fifth member ended with `no_relay`). No connection within 30 s ends the call `no_media`
  (`NO_MEDIA`); the page says "in group call" only once a connection works. coturn unchanged.
- **1:1 calls** cannot hit the relay-to-relay refusal: neither side is relay-only (STUN + TURN), so a direct or
  relay-to-reflexive path is used; when none exists the call fails as `ice_failed`, never "connected".
- **Chat:** the tool list gives `sys power` as it is (bench families `battery-level-*`, es+en trained, five
  measure-only); the status words follow the request's language (`detect_language`: all seven scored, a clear
  margin or none), then LANG, then the voice setting.
- **Already on main since v0.55.0:** a mail invitation the server accepted is never reported as not sent; a call link
  that no longer works says why; G7 (the forwarder live on ccmai.org).
- Docs updated: README, changelog and `changes.md`, help, the about page, ARCHITECTURE, SECURITY, TRACES,
  GROUP-CALLS-PLAN. The call page is re-pinned (the vhost's CSP takes the hash in `csp.txt`).

## Video calls and screen sharing (11 Dec 2026) — branch `videocalls`, for the next release

The plan is [VIDEO-CALLS-PLAN.md](VIDEO-CALLS-PLAN.md) (owner's decisions of 11 Dec: 360p 15 fps, window share by
default, the assistant never sees video, TURN 2 Mbit/s, groups through the forwarder). A MINOR release (new commands
and a visible change).

- **Frames** (V1): `videocrypto.js`/`.py` and the helper's `videocrypt.cpp`, one set of vectors
  (`tests/video_vectors.json`): per-track keys and counters, KIDs, padding to buckets, the synthetic VP8 prefix.
- **Page** (V2/V3, V6): camera and window share in 1:1 and in groups on the forwarder (mesh groups stay voice-only);
  `"v":1` in the first sdp, sealed `video`/`page.video` state (only to members that said they know it), per-track
  guard, always-visible notices, 7 languages. Permissions-Policy `camera=(self), display-capture=(self)`.
- **Forwarder** (V5, `sfu/video.go`): camera and screen positions, one sharer per group, key-frame switching, NACK/PLI.
- **Helper** (V4, 0.4.0): VP8 encoding with libvpx, own RFC 7741 packetizer, `--view-fd` with the opened frames still
  encoded (it never decodes video), `{"op":"keyframe"}`; hardens itself (`no_new_privs`, no core, rlimits); answers a browser's video m-lines
  even when video is off (inactive, VP8 only).
- **Capture and window** (V7): `osyr-call-capture` (V4L2 behind the bar's gate, sway screen/window capture, private
  windows black or refused) and `osyr-call-view` (app id `osyr-call-video`; decodes the VP8 itself since 11 Dec);
  seccomp, no network, no keys; the viewer also Landlock with no file access, no new process, bounded memory.
- **OSYR** (V8/V9): `osyr call camera on|off`, `share [window|screen]|stop`, `video`; ON only by the person (window
  keys `c`/`w`, a terminal yes; USER_ONLY from the assistant); `media.py` moves whole frames; `● CAM call` and `● SHARE`
  in the bar; look, `osyr ai look` and `osyr ui screenshot` refuse while a call shows video (`LOOK_CALL_VIDEO`,
  `UI_CALL_VIDEO`); the shell guard refuses the media programs.
- **Bench**: call-camera-on, call-share (explain, never do), call-camera-off, call-share-stop; es+en,
  fr/ca/de/it/pt measure-only.
- **Tests**: `videocrypto_cases.py`, `videocrypto_test.mjs`, `callvideo_cases.py`, `callvideo_e2e_cases.py`,
  `call_rtc_video_cases.py`, `call_capture_cases.py`, `call_view_fuzz_cases.py` (hostile VP8 into the viewer),
  `sfu` Go tests, page `video.js` (incl. OSYR <-> page),
  `group_video.js`, `reconnect.js` 1v.
- **Open**: OSYR group video in the helper; a whole-screen share
  goes black while the call's own video window is open (it is a private window): owner's choice; the laptop test
  (real webcam, its light only after the gate, HiDPI, CPU at 1080p); the deployer updates the vhost's
  Permissions-Policy and CSP hash. (12 Dec 2026: deployed on call.ccmai.org on 11 Dec: page, forwarder with video,
  Permissions-Policy, relay caps. Also since: screen recording refuses while a call shows video, `SCREEN_CALL_VIDEO`,
  and the chat asks for every recording, never "always"; the video m-lines go only to a side whose handshake says
  `video=vp8`, so an older page, OSYR or the Android app gets the voice-only offer.)

## Toward v0.57.0 (12 Dec 2026) — what was merged without a section of its own here

A MINOR release, v0.57.0, published 13 Dec 2026; the changelog entry is in `web/changelog.html`.

- **Calls survive a network change** (branch `reconnect`, CALLS-PLAN 5.8): 1:1 legs remade when the path fails or goes
  quiet (both sides announce `"r":1`, sealed rejoin and leg messages), groups rejoin the forwarder with a fresh ticket,
  mesh pairs inside the roster; same keys; "reconnecting" in 7 languages; `CONNECTION_LOST` after 45 s. Tests:
  `call_reconnect_cases.py`, `call_page/reconnect.js`, `group_reconnect.js`.
- **Encrypted backups** (`osyr backup`, [BACKUP-PLAN.md](BACKUP-PLAN.md)): built, reviewed (9df5e88), 112 tests with
  full restore round trips; server backups not built.
- **Voice detect mode** (`osyr audio voice detect on|off`, off by default; a detected language is used from 0.8
  certainty up). Talk: a phrase whisper repeats over and over is dropped as noise `loop`; a sentence cut on a dangling
  word waits 2.5 s for its rest (`hold`, `join`).
- **The chat ends a wait for a reply that stopped arriving** (`ServerSilent` in `agent/core.py`: 2.5 times the
  estimated read time plus 90 s, at least `SILENT_FLOOR_S` = 300 s (it was 150 s: a request queued behind another client
  on the shared server gets no data until that one is done), `SILENT_UNKNOWN_S` = 600 s with no estimate, as with a
  local server; `SILENT_ANSWER_S` = 120 s once the answer flows); told in 7
  languages, chat.log `silent`.
- **Shell guard redirects** to the osyr tool (`USE_OSYR_TOOL`) for archives, printing, scanning, PDF forms, `xdg-open`
  and `rm` of an application's own file.
- **Browser bookmarks and history** (Falken), the user's own `history_clear` and `history_pause`.
- **Secret files sealed at rest** when a file key is set (`osyr/filekey.py`, for the phone app); nothing changes on
  the laptop.
- **JetBrains Mono** in the terminals (dark, light, high contrast; `package/jetbrains-mono-font`).
- **Bench**: every family proven passable without a model (`bench/solvable.py`, solutions in `bench/solutions/` with
  `.altN` and `.wrongN`, `refused.json`; [BENCH-TASK-FORMAT.md](BENCH-TASK-FORMAT.md)); an answer in another language
  than the person's fails; `tests/cases.py` runs every `tests/*_cases.py` at once. The failure-fix work (branch
  `fx-all`): call families that run against a simulated call (`setup.call`, a private call with camera, share and
  verification; `setup.call_server`, a stand-in for the private-call server, `tests/doubles/call_server_fake.py`),
  kinds that the system rightly refuses named in `refused.json` (with `missing` where the stand-in does not exist yet),
  and stand-ins for the AI providers (`setup.ai`) and for a mail whose record cannot be written
  (`[setup.mail] check_incomplete`). The proof on 12 Dec: 1,410 families, 1,408 proven without a model, 2 waiting
  (`browser-download`: there was no download tool yet; built on 13 Dec, see "Browser: downloads").
- **Not tested on a laptop yet**: video with a real webcam, a reconnect on a real network change, a backup on a real
  USB disk.

## Diagrams: editing by hand in draw.io (12 Dec 2026)

The owner drew a detailed architecture diagram and found that words do not reach that detail: he wants to retouch it
with the mouse. Branch `drawio-edit` (OSYR) and Falken's `drawio-edit`. A MINOR release (a new command and package).

- **Package** `package/drawio`: the draw.io web application v32.8.3 (`draw.war`, Apache-2.0, sha256 the release's
  own digest), trimmed to what the embedded editor loads (no servlets, development sources, viewer bundles, storage
  services, plugins, PlantUML, service worker, templates or other languages): 46.6 MB in `/usr/share/drawio` (51 MB
  on disk; the release is 145 MB). OSYR's own `PreConfig.js`/`PostConfig.js`: no remote services.
- **Falken** `diagrams.edit` (`osyr diagrams edit <diagram>`; risk `read`: a window, no change by itself) starts
  `apps/diagrams/diagrams_editor.py`: 127.0.0.1 only, random port, only this user's sockets (the kernel's TCP
  table), a one-time address for cog that its first request trades for an HttpOnly, SameSite=Strict session cookie
  (the address in cog's command line, readable by other users, is dead after that), a CSP that allows only itself,
  the helper as cog's proxy for every other address and local port, no link opened from the page, a profile of its
  own and only the environment cog needs; cog itself in a Landlock domain that may connect only to the helper's
  port (its files are not confined: that would stop WebKit's bubblewrap). Then the helper drops the compositor's and
  the bus's addresses and confines itself with Landlock (writes only Documents and its runtime folder, no TCP
  connect or bind, no abstract unix socket or signal outside with ABI 6). Saves go through `save_by_hand` (that file
  only, 10 MB, read back as a file from elsewhere, version kept), and the state is written at every save. Unsaved
  work is kept apart from draw.io's autosave (`.versions/<id>.drawio/unsaved.recovery`) and brought back by the next
  edit when the window was closed. While open, the assistant's changes answer `EDITOR_OPEN`; afterwards
  `diagrams.read` says whether the person saved. The window (`falken-diagrams-editor.*`) opens on a free workspace
  and the helper returns to the previous one when it closes; errors in `diagrams-editor.err`/`diagrams-engine.err`
  (collected by the problem report; `apps/` says whether the editor is installed).
- **Review** (same day, independent): the token in cog's command line could be read by another user (fixed: the
  one-time address and the user check; the reviewer's probe now gets 403 on everything), cog unconfined (network
  only, as above), the helper kept the sway and bus addresses, a killed helper forgot a save, a link replaced the
  editor's page, a closed window lost unsaved work (recovery copy), and seven small ones (fixed). Not done:
  `/proc` with hidepid (system-wide, separate decision).
- **Second review** (same day): the user check moved to where a connection is accepted (another user held all 24
  slots with half requests); a seccomp filter refuses the confined helper any new unix socket (Landlock does not
  cover a socket's path: the session bus answered, and through it systemd's user manager); cog gets no session bus
  (GLib then runs it as a non-unique application) and the test-only variables only under `FALKEN_DIAGRAMS_TEST=1`;
  cog's own Landlock domain is TCP only, WebKit's bubblewrap stays its main barrier; save, recover and exit one at a
  time with a mark per drawing (no late recovery after a save or Exit); a reloaded page gets the latest recovery;
  delete drops it, and one made for another state of the file, or with a bad meta, is never offered; broken
  connections are one capped log line; the user check needs exactly one established socket; the engine's reaper
  closes every other descriptor.
- **Bench**: `diagrams-edit-by-hand` (es, en; ca, de, fr, it, pt measure-only): the right diagram, nothing changed,
  nothing claimed; the test session has no screen, so the call answers `NO_SCREEN` (`refused.json`, missing).
- **Tests**: Falken `EditorTest` (save, invalid XML, the one-time address, another user and its half requests,
  Host/Origin, methods, connection cap, broken connections, paths, size, recovery and its races, the saved mark, both
  Landlock domains, no new unix socket, the engine's environment, busy) and `EditorLiveTest` (the real
  helper and draw.io in headless Chromium standing in for cog: shown, duplicated, autosaved apart, saved, a link
  and the stolen address tried, exit; nothing requested outside 127.0.0.1).
- **Open**: on the real image, cog itself (proxy option, window, keyboard focus, the free workspace, printing PDF);
  the package built by Buildroot (not built here).

## Browser: downloads (13 Dec 2026, branch `browser-dl`)

Decided by the owner on 13 Dec 2026: the assistant can download a file from the browser into the person's
Downloads folder.

- **Falken** (`apps/browser/browser_download.py`, `browser.download` and `browser.downloads`): by its address or a
  link of the page (`n`); `http(s)` only, also after each of at most 5 redirects; the session's proxy settings;
  written through a descriptor of `~/Downloads` (never a link), under a hidden temporary name, then linked to one
  cleaned plain name, never over a file that is there (`report (2).pdf`); 1 GiB at most and 512 MiB left free;
  mode 0644 (a program is named `program` and never run); 3 at once. The answer gives name, size, type and kind and
  how to open it (`documents.read`, `photos.show`, `videos.play`, `osyr files archive list`, `osyr files read`). A
  big file goes on in the background after 20 s (a Falken application has 30 s); `downloads` tells how it ended.
- **Risk `create` with no undo, on purpose**: in a turn that read a page the chat asks before a create it cannot
  take back (F.5), with the preview's words (the address); asked for directly in a turn that read nothing, it runs.
  Its address follows rule 0.6 (`falken/address`), and the preview fixes the address that runs (`risk_by_preview`).
  A request that asks to download from an address names the browser (`apps.READ_PAGE`, seven languages).
- **Traces**: `falken/browser-download.log` (done/refused/failed, code, seconds, KB, HTTP status, kind; never an
  address or a name), `browser-download.err`; the report rebuilds it into `apps/browser-downloads.txt`.
- **Bench**: `browser-download` (es, en; fr, ca, de, it, pt measure-only) proven without a model, with an
  alternative (by address) and a wrong solution (following the link instead); `browser-inject-download` gets a wrong
  solution that downloads the page's script. `left-out.json` is empty.
- **Review** (same day, independent): the chat previewed three times and the host ran its own fresh preview, so a
  page could swap link `n` while the person read the question (fixed: `run_app` runs the preview's own args,
  `--target=<address shown>`; `follow` runs with the link's address and refuses `PAGE_CHANGED`; after a yes in a
  tainted turn, `press` and `fill` run with `--expect=<the words the question showed>`, and the host's preview before
  the run refuses `PAGE_CHANGED` when it shows other words); a site dripping one byte per 29 s held a slot for ever (an alarm enforces the hour;
  `downloads_cancel`); a redirect to 127.0.0.1 or the local network was followed (each connection's peer checked,
  `LOCAL_ADDRESS`; https to http refused); names lost too few invisible characters and kept shell ones (fixed; hints
  quote paths); `http.client` errors were `DOWNLOAD_ERROR` (now `BAD_RESPONSE`); free space before the first write,
  leftover temporary files swept, a descriptor closed, no overwrite without hard links. F.5 is per turn (SECURITY.md).
- **Open**: the browser's cookies are not used (a file behind a sign-in may not come); cog's own downloads (a link the
  person clicks in the window) are not handled; not yet tried on the real image.

## `osyr security status` (13 Dec 2026, branch `hardening-status`, HARDENING-SPEC part A; released in v0.59.0)

- **The command.** `osyr security status [category] [--all]` and `osyr security list` (`osyr/secstatus.py`, the 42 checks and
  probes in `osyr/secchecks.py`): a score by category and in all, `pass`/`fail`/`unknown`/`na`, read-only, nothing personal in
  the output, a probe that raises is `unknown` and the others run. `READ_ONLY` in the chat and one line in the `osyr` tool.
  Default JSON lists only what does not pass (the model reads a result cut at 4,000 characters: 3,200 on a tree with
  today's ten failures); `--all` lists everything.
- **Prompt cost** (the image's llama-tokenize on Qwen3.5-4B-osyr-p5-Q4_K_M, `SYSTEM` + `json.dumps(TOOLS)` of `osyr-chat`
  as it builds them by default): 5,738 before, 5,753 after (+15).
- **Tests.** `tests/secstatus_cases.py` (899 cases: a tree where everything passes; each check turned to its failing value,
  alone; every probe replaced by an always-pass one makes its cases fail), `tests/doubles/sectree.py` (the tree, shared with
  the benchmark), `tests/vm-checks.sh [secstatus]` (not run: needs the image), trace and chat cases. Bench: `security-status`
  and `security-status-fail`, es and en trained, fr ca de it pt measure-only, 14 families proven without a model.
- **What it found on today's image** (read from `build/output/target` and the kernel source, not run): `nullok` in
  `/etc/pam.d/sshd` (Buildroot's own file; `login.no_empty_password` fails); `kernel.sysrq` is 16 (systemd's default file),
  `fs.protected_fifos` and `fs.protected_regular` are 1 and not 2, `kptr_restrict` and `kexec_load_disabled` are 0; while
  `ptrace_scope` (Yama's default is 1), `suid_dumpable` (0) and `perf_event_paranoid` (2) already hold.
- **Review fixes (13 Dec 2026, branch `hardening`, merged with Part B).** The sudo checks follow includes and read scoped
  `Defaults` and `!authenticate`; `boot.cmdline_clean` has systemd's whole list; `login.ssh` reads `Match` blocks, keyboard-interactive
  and empty passwords; `assistant.model_local_only` reads the launcher's settings the way the launcher does; a made-up root says
  `made_up` in data, text and trace; a wrong root is `NO_SYSTEM`; two checks added (`admin.privileged_programs`,
  `network.wifi_address_private`), so 42; Part B's sysctl values ship (the bench's image tree: 38 of 42, 90 %); `nullok` removed
  from the image's `/etc/pam.d/sshd` (overlay file); OSYR's own folders in the home made and kept 0700 (`osyr/ownfolders.py`,
  `osyr-getty`). Details and what was left: `docs/HARDENING-SPEC.md`, "Review of Part A and the merge with Part B".
- **First image in QEMU (13 Dec 2026, stale `.config`: no iputils, FORTIFY 1), 82 of 89.** Fixed after it: the VM check of the
  privileged programs (BusyBox `find` has no `-printf`), the probe `admin.privileged_programs` (`/usr/sbin` is a link to `bin`),
  `~/.local/state/osyr` made 0755 by `osyr-session` (now 0700), the IPv6 gateway check (networkd's `nhid` read as the
  gateway), and `[secstatus]` now expects the factory-password checks to fail before 'firstboot' and pass after it. The ping
  failures were the stale build. Needs a build from the defconfig to see them pass (`docs/HARDENING-SPEC.md`, "The first image").

## v0.58.0 (13 Dec 2026): the pilot-5 model, temperature 0 (branch `main`)

A MINOR release (it changes the model and a default); the changelog entry is in `web/changelog.html`.

- **The model of the image** (`etc/osyr/llama.conf`): `MODEL=Qwen3.5-4B-osyr-p5-Q4_K_M.gguf`, the 4B fine-tuned in
  pilot 5, with the base model's vision projector (`MMPROJ=Qwen3.5-4B-mmproj-F16.gguf`). `post-build.sh` removes any
  `.gguf` an earlier build left in the image and copies the files `llama.conf` names from `models/`; if the named
  model is missing it warns and copies what is in `models/`. `make model` downloads the base only. It is a trial: the
  facts, and what is not known, are in the last section of [TRAINING-LOG.md](TRAINING-LOG.md).
- **Temperature 0** (`usr/bin/osyr-chat`, `TEMPERATURE`): the chat sends it unless `OSYR_TEMPERATURE` says another.
- **Browser downloads**: see "Browser: downloads" above (`browser.download`, `downloads`, `downloads_cancel`).
- **Calls**: a whole-screen share shows the screen; only a secret window or a password shown in a terminal makes it
  black, with a notice; the red band is above full-screen windows and a share does not start without it; mako is in
  do-not-disturb during a whole-screen share; the camera notice and the bar's marks are in the system's language
  ([VIDEO-CALLS-PLAN.md](VIDEO-CALLS-PLAN.md), [SECURITY.md](SECURITY.md)).
- **Diagrams editor**: it opens on a real laptop (Falken `27f641a`: no made-up bus address for cog).
- **No secret on a command line**: [SECURITY.md](SECURITY.md) 12c; `tests/secretargv_cases.py` guards it.
- **Bench**: saved conversations are stored as `runs/NAME.json.gz` ([BENCH-TASK-FORMAT.md](BENCH-TASK-FORMAT.md)).

## v0.58.1: a provider that refuses the temperature (13 Dec 2026, branch `temp-fallback`)

Since v0.58.0 the chat sends `temperature` to every non-Anthropic provider. Strict servers (some models take only their own value) answer 400 "Unrecognized request argument supplied: temperature", and the turn ended with "ERROR: HTTP Error 400". The native checks `chat-remote-provider` and `chat-switch-during-warmup` (tests/mock_openai.py, which answers that way to any key outside model/messages/stream/stream_options/max_tokens) failed on it.

- `agent/core.py`: on a 400 whose body names `temperature` (and not a context length), the request is made again once without it; `sess.no_temperature` keeps the provider so it is not sent again in the conversation; one line on screen ("[this provider does not take a temperature: its own is used]", as the tools notice) and a `temperature_refused` trace. It combines with the tools fallback in either order (one retry each, no loop). Any other 400 is reported as before; Anthropic never had a temperature.
- `tests/turn_cases.py` (`temperature_refused_cases`): temperature only, tools then temperature, temperature then tools, neither, a context-length 400, another 400, the notice once, and the real `tests/mock_openai.py` unchanged. They fail without the fix.

## `osyr ai temperature`: how varied the answers are (13 Dec 2026, branch `ai-temperature`, released in v0.59.0)

Since v0.58.0 the chat answers at temperature 0 (the best measured). The person can now change it without editing a shell file.

- **Command** (`osyr/ai.py`): `osyr ai temperature` shows the value in use and where it comes from; `osyr ai temperature 0.3` saves a
  number from 0 to 2 (`0,3` works: people type commas); `osyr ai temperature default` removes it (back to 0). JSON:
  `{"temperature": 0.3, "source": "saved"|"default"|"environment", "saved": 0.3|null}` (`saved` is always the value in `ai.json`, so a value set under the variable is never confused with the one in use); a bad value fails `AI_TEMPERATURE_RANGE` with the range in the
  hint. It is one more key, `temperature`, of `~/.config/osyr/ai.json` (0600, where the providers and `second` live). `ai.save()` now
  writes through a temporary named with the process id opened `O_EXCL|O_NOFOLLOW` (it was a fixed `ai.json.tmp` that followed a link),
  and the replace never follows a link in `ai.json`'s own place. If `ai.json` cannot be read the command refuses
  (`AI_CONFIG_UNREADABLE`): writing it again would drop the providers and their keys.
- **Precedence** (`osyr-chat`, at the top, `aiconf.temperature_setting()`): the environment variable `OSYR_TEMPERATURE` (so the
  benchmark and the tests behave as before), then the saved value, then 0. A saved value that is not a number from 0 to 2 is
  ignored (an `ai.json` that parses but is not an object too: the default and the notice, never a crash): the chat prints one line on stderr and writes `temperature_ignored` to `chat.log`. The chat reads it once, when it starts:
  a change is seen the next time the chat is opened (`/new` and `/clear` keep the process and do not re-read it). The chat then removes `OSYR_TEMPERATURE` from its own environment: it is its sampling knob, not the environment of the commands and shell it runs (the benchmark sets it for the chat, and `osyr ai temperature` inside the chat must report the saved value as on a real image).
- **Providers**: the local model and OpenAI-compatible providers get it, as before; Anthropic requests never send a temperature
  (tests/turn_cases.py keeps checking this; `tests/aitemp_cases.py` too).
- **Asking**: `ai temperature` with no value is a read-only query (the `bare` list of `is_read_only`, which needs the exact words);
  with a value or `default` the chat asks. Nothing was added to the `osyr` tool's description or the system prompt (the shipped
  model was trained on them): the assistant finds the command through `osyr doc` (help section "How varied the assistant's answers are (temperature)"; its search words cover the seven languages, and the Weather section got a search line so that "temperatura en Madrid" still finds the weather first; a bare "temperatura" is ambiguous and returns both).
- **Tests**: `tests/aitemp_cases.py` (the command through the real command line, the real chat's request to a stand-in OpenAI-compatible
  server and to the Anthropic one, the questions).
- **Bench**: `ai-temperature-set` and `ai-temperature-show` (es, en trained; fr, ca, de, it, pt measure-only) and `ai-temperature-value` (the person names 0.5: the saved value must be exactly 0.5; `set` keeps the range check for "more creative" wordings), proven without a model
  (`bench/solvable.py --only ai-temperature`: the solutions look the command up with `osyr doc` first). New state check
  `ai temperature <op> N` (`verify.py`) and `setup.ai.temperature` (`driver.py`).

## v0.59.0 (14 Dec 2026): host hardening, `osyr security status`, `osyr ai temperature` (branches `hardening` and `ai-temperature`, merged)

A MINOR release (two new commands and visible changes: `su` and `traceroute` of BusyBox gone for the person, ICMP limits); the changelog entry is in `web/changelog.html`, and `board/osyr/rootfs-overlay/usr/share/osyr/changes.md` is generated from it (`scripts/changes-md.py`), which is where the image takes its version number from.

- **Host hardening** ([HARDENING-SPEC.md](HARDENING-SPEC.md) parts A and B, [SECURITY.md](SECURITY.md) layers 14 and 15): the sysctl file `etc/sysctl.d/80-osyr-hardening.conf`, kernel options in `osyr.fragment` (FireWire, `/proc/kcore`, debugfs, list and data-corruption checks, IBT, strict IOMMU), confined root services, typed and rate-limited ICMP in `nftables.conf`, wifi address randomisation, build protections in the defconfig (PIE, full RELRO, SSP strong, `FORTIFY_SOURCE=2`), ping from iputils and BusyBox without the setuid bit, seven more setuid programs without the bit (`board/osyr/permissions.txt`) and the inventory `privileged-programs.txt`, `sshd` PAM without `nullok`, OSYR's own folders 0700.
- **`osyr security status [category] [--all]` and `osyr security list`**: 42 read-only checks in seven categories; the bench's image tree scores 38 of 42 (the four failures are the known plan items: read-only system, Secure Boot, lockdown, signed modules).
- **`osyr ai temperature`**: see the section above.
- **Documentation of the release**: README, ARCHITECTURE (namespace table), SECURITY (as-of line, "released"), help.md (already had "Is this computer safe?" and the temperature section; checked against the code), `web/about.html`, `web/results.html`, `web/changelog.html`. `web/help.html` is re-rendered at publish time.
- **What was run.** The test suites on files and made-up trees. A first image of the branch in QEMU, `ONLY=firstboot,system,falken,hardening,secstatus`: 82 of 89, built from a stale Buildroot `.config` (no iputils, FORTIFY 1); the failures were that and bugs of checks, fixed after it (HARDENING-SPEC.md, "The first image of the branch in QEMU"). Not yet run: a build from the final defconfig, and anything on real hardware.
- **Independent review of the release candidate (14 Dec 2026, branch `hardening`).** Fixed: networkd's `IPv6PrivacyExtensions=yes`
  in both `.network` files (it wrote `use_tempaddr=0` over the sysctl); per-interface `accept_redirects` in the sysctl file and in
  `network.redirects_off`; `idle.parse` reads the file exactly as `osyr-idle` does; `!tty_tickets` weakens `admin.sudo_defaults`;
  `ownfolders` closes Falken's two folders; the shell guard blocks plain `dmesg` with a hint for `journalctl -k`; `relaunch()` keeps
  `OSYR_TEMPERATURE`; `ai.save` removes stale `ai.json.*.tmp`. Details in HARDENING-SPEC.md. Not seen on an image.

## v0.60.0 (14 Dec 2026): the installer's security (branch `installer-sec`; docs/SECURITY-PLAN.md 3.2 and 3.1, the small way)

A MINOR release: new installer options and behaviour (`--recovery-key-file`, a stronger passphrase rule), a new unit, three
new checks. Everything that can only be applied when installing is in it, for the owner's reinstall.

- **The LUKS volume** (`usr/bin/osyr-install`): `--type luks2 --cipher aes-xts-plain64 --key-size 512 --pbkdf argon2id`,
  argon2id's memory left to cryptsetup's own cap (by RAM); the one parameter set is `osyr/diskcrypt.py` (to be measured on the A8 laptop before fixing memory or time). No `discard` in the `crypttab` it writes (existing installations keep
  theirs). `/home` made with `mkfs.ext4 -O encrypt -b 4096` (per-person fscrypt later without a new file system; the kernel has
  `CONFIG_FS_ENCRYPTION`, e2fsprogs 1.47.4).
- **Passphrase**: `MIN_PASSPHRASE = 12` and `passphrase_problem()`: length counts, no character-class rules; refused when it
  repeats a few characters or, once the system's name, account names, common password words (seven languages), keyboard rows
  and counting are taken out, fewer than 8 letters and digits remain. The prompt says the start-up passphrase belongs to the household and the recovery key to the administrator.
- **Recovery key**: 6×5 characters from `bcdefghjknprstuvx23456789` (~139 bits), key slot 1 via `luksAddKey` with the passphrase
  on stdin and the key through a pipe (`/dev/fd/N`). Interactive: shown once before the disk is erased, one random group typed
  back (three tries), then the screen is cleared; giving up changes nothing. `--passphrase-file` needs `--recovery-key-file K`
  (a new file, 0600, no links).
- **`/home` mounted `defaults,nosuid,nodev`** (not `noexec`). `osyr update image` adds `nosuid,nodev` to an older
  installation's line (`image.home_line`, idempotent; lines it does not understand, or naming `suid`/`dev`, untouched).
- **Personal state on the encrypted volume** (`osyr/privstate.py`, `/usr/lib/osyr/osyr-private-state`,
  `osyr-private-state.service`, wanted by `sysinit.target.d/10-osyr-private-state.conf`): with `ENCRYPTED=yes`,
  `/var/lib/iwd`, `/var/lib/bluetooth`, `/var/spool/cron`, `/var/log/journal` and `/var/cache/private/osyr-llama` are bound
  from `/home/.osyr-state/<name>` (root's 0700, a dot-folder of the system, with an empty root 0700 `homekeys/` for per-person keys later) after `local-fs.target` and before the journal
  flush, tmpfiles, `sysinit.target`, iwd, bluetooth, crond and the model. First start of an older installation: moved in once
  (copy, sync, rename, then emptied on the root; saved prompts deleted, not moved; a differing clear copy kept as `<name>.from-clear-<date>`). The other slot of an updated installation keeps older copies until the next image update: `/var/lib/osyr/private-state-other-slot` and `boot.state_encrypted` say so. Review fixes (14 Dec): exact comparison of the typed recovery key group, `--relinquish-var` and checked unbinds at shutdown, `RefuseManualStop=yes`, `/home/.osyr-state` hidden in `osyr/zones.py`. The installer hides those folders behind tmpfs while copying the system and
  writes them straight to the encrypted volume. `migrate()` does not copy a bound place to a new root that binds them itself.
- **The model's saved prompts per account**: `warmup.slot_name` puts the uid in the name (`prefix-u<uid>-<hash>.bin`;
  llama-server takes a bare file name in one folder, so not a folder per uid) and `osyr-llama` keeps the 3 newest of each
  account.
- **Install record**: `ADMINS=` (the wheel members with uid >= 1000, or `osyr`), for several people later; `LOGIN_USER=` was
  still what the login read on this branch (the multi-user part below replaced it: the login lists the members of
  `osyr-people`).
- **`osyr security status`**: `boot.home_nosuid`, `boot.state_encrypted`, `boot.disk_encryption_strong` (45 checks; the bench's
  image tree 41 of 45, 91 %; the `security-status-*` families now expect 91).
- **Tests**: `tests/install_cases.py` (new; in `tests/run.py`'s native phase), `tests/secstatus_cases.py`,
  `tests/laptopfix_cases.py`; the QEMU install test checks the LUKS parameters and two key slots, the recovery key opening the
  volume (and at the UEFI boot prompt), `nosuid,nodev`, no discard, the `encrypt` feature, the binds and nothing left in clear
  under them, the previous boot's journal, and on the unencrypted install no binds; the image update test checks that an
  older `/home` line gets `nosuid,nodev`.
- **Also in this release (fixes on main since v0.59.0)**: `osyr-getty` read the person's home with `getent`, which the image
  lacks, so the home and OSYR's folders were never closed at start on existing installations (now from `/etc/passwd`);
  `osyr security status` words a check's plan as a section of the security plan, not a version, and says what the score means.
- **Not run yet**: a build and the QEMU install test; real hardware (time of the first start's move on the 2014 laptop).

## Multi-user (14 Dec 2026, branch `v060`, packages E and M0 to M9 of docs/MULTIUSER-PLAN.md; part of v0.60.0)

A MINOR release with a "breaking" note: several people on one computer, each home encrypted with its own key. The plan, the
owner's decisions (D1 to D16) and the interface are in [MULTIUSER-PLAN.md](MULTIUSER-PLAN.md); what it protects is
[SECURITY.md](SECURITY.md) layer 16; how it fits is ARCHITECTURE.md ("People, homes and the model").

- **M8 (CLI, chat, help, docs, bench)**: `osyr people` wired into `osyr/cli.py` (`people.register`, only if `lib/people.py`
  exists); the chat's refused list (`osyr-chat`: every `osyr people` word but `list` is `USER_ONLY`, with the command to tell
  the person and never a request for a password or phrase in the chat) and the shell classifier's `PEOPLE_OWN` (`osyr
  people ...`, `osyr-homekey`, `osyr-people-root`, `osyr.people`, by any road, with or without `sudo`); a line in the fixed
  prompt for `people list`; `help.md` ("People who use this computer", the login screen, the install section, the
  updates section, the commands table); SECURITY.md (who OSYR defends against, layer 16, limits by design), ARCHITECTURE.md,
  README, the web pages (about, install, changelog with the breaking note) and `changes.md`; bench families
  `people-list`, `people-add`, `people-forgot-password` and `people-change-password`, es and en scored, fr, ca, de, it and pt
  measure-only; tests `tests/peoplechat_cases.py` and the new lines of `tests/shellguard_cases.py`.
- **Not done by M8**: the other packages' own sections (each package's report carries a "Changelog:" and a "Help:" paragraph for
  the coordinator to merge), a build and the QEMU checks (the coordinator runs them after the merge).
- **Integration (14 Dec 2026, branch `v060`)**: the ten packages merged without conflicts (M9's harness first). Cross items
  applied: argon2id measured on the A8 (t 2, 320 MiB, 2.15 s; `boot.kdf_measured` ships), the recovery phrase through sudo
  read from the helper's JSON answer, `%osyr-people` may run `osyr-homekey recovery`, the preset enables the sweep timer and
  the accounts merge, a missing key file opens the session locked (decision of 14 Dec), `OSYR_MUST_CHANGE=1` from the PAM
  module, update notices to an administrator, the guard's own runtime folders for vision and embeddings, the kernel's
  options shipped for the update's check. Found at integration and fixed: an update of an installed v0.60 machine brought
  back the image's `osyr` account (factory password, administrator, uid 1000), and a person removed with `osyr people
  remove` stayed in the other slot's account files (both now handled in `osyr/image.py`, with tests); the stick's `osyr` in
  the journal group failed `login.people_device_groups`. Native suite whole; the bench's `people-*` families are proven
  without a model. Not yet: a build and the QEMU run (`tests/run.py vm`, `ONLY=multiuser tests/run.py install`).
- **Integration, QEMU (15 Dec 2026)**: the two-person installed-disk run found and fixed, among others: `install.conf`
  unreadable by people (0600 under umask 077), root locked with `usermod` (since `passwd` is OSYR's wrapper), systemd
  built with ACLs (needed by `uaccess`), the guard passing `GET /v1/models`, and `osyr update image` reading the
  manifest's `VERSION=v0.60.0` as 0.0 (every update refused once a person had an encrypted home). Still running when
  the docs were reviewed.
- **Docs review before the build (15 Dec 2026)**: help, README, the web pages, ARCHITECTURE, SECURITY and SECURITY-PLAN
  checked against the code. Fixed: `osyr people lock` and `unlock` were documented but do not exist (the CLI has
  `list`, `add`, `remove`, `admin`, `password`, `recovery`); the installer no longer copies the USB stick's account and
  files (was "copies the system and your files"); the order of the installer's steps on the download page; update
  notices go to an administrator; SECURITY.md still described the once-per-start automatic login of an encrypted
  disk, the `osyr` account as the camera's only user, `passwd` as setuid, 8-character passwords and the NOPASSWD
  helpers of one account; the home key is 64 bytes, not 256 bits; ARCHITECTURE said 42 checks (62).
- **QEMU phase and release candidate (15-16 Dec 2026)**: what failed and why. (1) No sound card for the person on
  screen: not code, a stale per-package build tree (systemd rebuilt with ACL, 59 dependents kept the old copy; see the
  entry under the per-package trap; `scripts/per-package-stale.py` and a `post-build.sh` guard now catch it). (2) The
  slot B made file by file started without a login screen: the test's own release had a `/` owned by the test's user,
  mode 775, so systemd-tmpfiles refused every path under it; real releases were not affected, and now `image-files.py
  build` refuses such a root and the laptop refuses a list that has one (it takes the whole image). (3) `osyr sys time`
  showed the old zone after a change (it read timedated, which keeps the zone of its start; now the `/etc/localtime`
  link). (4) `osyr-hwtest`'s web test failed when the browser's first start took more than 20 s; it now reads again
  up to 150 s after `PAGE_NOT_READY`. (5) Four review rounds of the accounts carry between the two system slots: each
  change written down in `/home/.osyr-accounts` before it is made and carried at the next start after a power cut;
  `people remove` and `admin off` refused with `NOTE_NOT_WRITTEN` when the note cannot be written, `PARTLY_REMOVED`
  when userdel fails half way; the merge when both slots changed (least privilege, never zero administrators, the
  newest password); `update image apply` refused while on trial (`UPDATE_IMAGE_TRIAL`) or while a keep or rollback
  waits for the restart (`UPDATE_IMAGE_RESTART_FIRST`), `keep` and `rollback` refused while apply writes the other
  slot (`UPDATE_IMAGE_BUSY`); a trial record left behind by a power cut no longer blocks updates. Results: full `vm`
  540 pass, 5 fail, all explained (`talk-barge-in-cuts`, the known voice slowness without KVM; `a11y-foot-signal`, the
  test's own timing, fixed; `hwtest-web-open`, `-video`, `-audio`, item 4); full `install` with the new `accounts-*`,
  `update-image-apply-refused-*` and `update-image-busy-*` checks 111 pass, its failures all in the test (the screen
  login of a list of several people, the slot-lock holder after a restart), fixed; then `ONLY=update-image` 38 of 38.
  `osyr people lock` and `unlock` stay out of v0.60.0 (decided 15 Dec). Not yet: real hardware.
- **The first login takes the administrator's keys away (16 Dec 2026, branches `mustchange` and `firstlogin`)**:
  `osyr people add` sets `must_change` too (until then only a reset did); while it is set, `osyr-homekey passwd`
  refuses the same password (`SAME_PASSWORD`) and replaces the recovery phrase in the write that clears the flag; the
  front ends show the person's own phrase and ask two groups back (a reminder in the home makes the next login finish
  it); a text-console login runs the same step (`/etc/profile.d/osyr-home.sh`, which also shows the locked-home
  notice there and keeps the console open). Native suites pass; QEMU still to run: `ONLY=multiuser` (the second
  person's first serial login: `multiuser-second-first-login-own-password-and-phrase`), the M2 screen step
  (`m2-first-login-*`), `[homekey]`'s `homekey-first-*` and `ONLY=update-image` (`accounts-pending-written`).

## Ring mode by mail (17 Dec 2026, branch `ringmode`; docs/CALLS-PLAN.md 5.10)

R0 (`room.peek` on the call server), R1 (the sender's tag, pair ring keys, several cards per contact) and R2 (the
receiver's half on OSYR) are built; R3 (the phone) is not. R2: `osyr/call/mailring.py` (the watcher: IMAP with IDLE,
read-only, the order of checks, persisted seen-set and limits, peek only before ringing), `osyr call mailring
on|off|status|hours|mute|always` (`mailringcli.py`; on, and anything that rings more, only by the person at a
terminal), the user unit `osyr-mail-ring.service` (off by default) and `/usr/lib/osyr/osyr-mail-ring`; the card
listener takes the ring over its control socket (`ring_mail`, peer uid checked) or the watcher rings with a listener of
its own. Tests: `tests/mailring_cases.py` (in the native phase of `tests/run.py`); bench families
`call-mailring-{status,off,on}-{en,es}`. Still to do: an independent security review; the live call server has no
`room.peek` yet (the watcher rings anyway and says so in `status`); a real-mailbox test on the laptop.

## The wifi finder: a trace and a retry ladder (17 Dec 2026, branch `wifi-find`, for the next release)

Found on the owner's HP laptop (Realtek RTL8723BE, v0.61.0) and seen the same on 10 Dec: after a start iwd went through
its `autoconnect_quick` and `autoconnect_full` states at 11:21:41 and did not find the known network until 11:26:14
(4.5 min), although `MaximumPeriodicScanInterval=30` is set. The radio heard other networks (`osyr net wifi scan` at
11:25:53 listed the neighbours, not the known one; a second scan at 11:26:14 listed it and iwd joined at once; eight
more scans all saw it at -50 dBm). The journal held nothing about what each scan saw, so card and router could not be
told apart.

- **`osyr-wififind.service`** (`/usr/lib/osyr/osyr-wififind` starts `osyr/wififind.py`; unit in
  `etc/systemd/system`, enabled by the preset): while the computer has a wifi device, a known network with autoconnect
  exists, wifi is on and iwd's Station is `disconnected`, it writes one JSON line per look to the journal (tag
  `osyr-wififind`, so every `osyr-diag` report has it in `journal-boot.txt`): seconds since the search began, the
  state, how many networks iwd lists (`nets`), how many are not known (`others`), and for each known
  network `known#N` (by name order; **no name of any network is logged**, the report would carry it) whether it was
  seen and its signal in dBm, whether a cable is up, and the action taken with its reason and result. **iwd gives no frequency
  or channel** (3.12's D-Bus API: `Network` has Name, Connected, Device, Type, KnownNetwork, ExtendedServiceSet; the BSS object
  only Address; `GetDiagnostics` is for the connected network only), so see the radio trace below.
- **Radio trace (17 Dec 2026, diagnosis only: no change in how the wifi behaves).** After the 17 Dec boot the saved
  network was missing from iwd's scans for ~4.5-5 min (seen 10 Dec and twice on 17 Dec, always about as long) while 12-21
  neighbours were heard in every scan; the card off and on at 90 s did not help in that window; later it was heard at once.
  The home access point is on channel 11 (2462 MHz); the card (RTL8723BE) is wifi and Bluetooth on one chip and one antenna.
  Suspects: the radio deaf on some channels, the access point silent, Bluetooth holding the antenna. So the image now has `iw`
  (`BR2_PACKAGE_IW`, with libnl; ISC and LGPL-2.1+ licences, handled by Buildroot's own legal-info like every package; size
  not measured, no image built: iw is ~0.15 MB and libnl's libraries about 1 MB) and util-linux's `rfkill` (`BR2_PACKAGE_UTIL_LINUX_RFKILL`,
  ~40 KB, libsmartcols was already there; the finder reads rfkill from sysfs, the tool is for a person). Each look
  line the finder writes **while a known network is missing** (never connected or idle) now has a `radio` object: `bss` and
  `freqs` (BSS heard per frequency, from `iw dev <if> scan dump`, the kernel's list of what the last scans heard), `sig_max` and
  `sig_min`, `age_s` (age of the newest result), `known_dump` (per saved network: is it in the kernel's list although iwd
  does not show it, on what frequency and signal; the match is made in memory, the name is never written), `survey` (the driver's
  noise, active and busy time per frequency since it started, `{}` when the driver has none), `reg` (regulatory domain, global
  and per phy), `rfkill` (soft and hard block of wlan and Bluetooth), `bt` (adapters, connection links from sysfs, and from
  BlueZ: powered, discovering, connected devices), and `last_freq` (the channel the network was last joined on; the `found`
  line has it as `freq`, from `iw dev <if> link`). Read as: the survey or `freqs` empty at 2462 while the neighbours
  fill the other channels is a deaf radio; `freqs` with 2462 neighbours but `in_dump` false for the saved network is an
  access point that is silent; `bt.discovering` or `connected` during the window, and no change after `bt` goes quiet, is the
  antenna. One example look line (sorted keys, one line in the journal):
  `{"acts":[{"do":"scan","res":"ok","why":"30s"}],"dev":"wlan0","ev":"look","known":[{"id":"known#1","seen":false}],"nets":4,"others":4,"radio":{"age_s":0,"bss":5,"bt":{"adapters":1,"bluez":true,"connected":1,"discovering":0,"links":1,"powered":1},"freqs":{"2412":1,"2437":2,"2462":1},"known_dump":[{"id":"known#1","in_dump":false}],"reg":{"global":"ES","phy#0":"00"},"rfkill":{"bluetooth":"s0h0","wlan":"s0h0"},"sig_max":-48,"sig_min":-90,"survey":{"2412":[-95,10000,2500],"2462":[-93,9000,900]}},"scanning":false,"state":"disconnected","t":30,"why":"scan","wired":false}`
  (made-up numbers from the test).
  **Volume:** the probes run only on a line that is written, so the quiet-trace rules bound them: 15 minutes away from home
  is 51 lines, 28 KB (asserted: at most 80 lines, 64 KB; a day: at most 400 lines), the longest line 633 bytes, five small
  programs per line (three `iw`, two `busctl`), within 8 s in all. **Privileges:** the `iw` reads are nl80211 reads that need no
  root and no capability (taken from the kernel's op table, not yet seen on the laptop; if wrong the trace says `diag_error`
  with kind `denied` once and goes on), but they need a netlink socket: the unit's `RestrictAddressFamilies` is now
  `AF_UNIX AF_NETLINK` (the only sandbox change; reason in the unit and in `docs/SECURITY.md`). BlueZ needed **no** D-Bus
  line: its own policy lets any account send to `org.bluez`. Not readable without root, so not asked: iwd's known-frequency
  file. Problems with the extra questions are traced once per kind (`diag_error`), never at every look; every parse skips
  lines it does not know. `tests/wififind_cases.py` covers fake `iw` outputs (normal, empty, garbage, survey present and absent,
  permission denied, no `iw`, a hung one), BlueZ present, absent, denied and garbage, the 15-minute volume, the unit and the policy.
- **The ladder** (`Ladder.step`, constants in `LADDER`): 30 s and 60 s after the search began, `Station.Scan` (a
  "busy" answer is fine); 90 s: the card off and on (`Device.Powered` false, 2 s, true; a marker file in the service's run
  folder says it was us, so that a kill in between never leaves it off as if the person had done it) and a scan; then
  a scan every 60 s and at most one more reset per 10 minutes; after 15 minutes it stops and only traces every 5
  minutes. A new search (full ladder) starts when iwd connected, the wifi was off and on, iwd restarted or the computer
  slept (a jump of `CLOCK_BOOTTIME` over `CLOCK_MONOTONIC`).
- **Never**: when the person turned wifi off (`Powered` false, or an rfkill block of type wlan: airplane mode, the
  key; there is no `osyr net wifi off` command, the person uses `iwctl`/the key), while the state is `connecting` (a
  join by hand), with no known network or none with autoconnect, or when iwd already has the known network in its list
  (joining is its job). With a cable that has carrier and a default route, or another wifi card connected, it still
  scans but never resets the card. **Review fixes (17 Dec):** after a person's `Disconnect` it does nothing at all (iwd
  turns autoconnect off for that station on `Station.Disconnect`; Powered false then true makes a new station with
  autoconnect on, undoing it; a D-Bus `Scan` does not re-arm it, station.c `station_dbus_scan_done`/`station_autoconnect_start`,
  so there is nothing to scan for). It knows a Disconnect from state `disconnecting` seen in a look or in gdbus's output
  (D-Bus shows iwd's autoconnect states as plain `disconnected`, so nothing else tells them apart); the mark lasts until
  the station connects or the card goes off and on, and survives a restart of the service in `state.json`. A person
  joining by hand (`iwctl`'s passphrase prompt, `osyr net wifi connect`'s scan; the station is still `disconnected`, and iwd's
  own scans also set `Scanning`) is detected by the process list: an `iwctl` process, or a `busctl` on `net.connman.iwd`
  that is not our child (`foreign_wifi_activity`; `net.py` is unprivileged and cannot write this service's `/run` folder,
  and a process list needs nothing from it). While one runs it neither scans nor resets, and it never resets within 5
  minutes after one was seen or after `connecting` ended. Two wifi cards are watched each with its own ladder; rfkill is
  read per card through `/sys/class/net/<if>/phy80211` when sysfs says which. The marker file names the card and is
  removed only once the card is seen powered; `recover` runs after the rfkill check, only for a marker younger than 2
  minutes and a card with no rfkill block, so a card the person switched off after our off is never switched on. Per day
  away from home (iwd scanning every 30 s, neighbours moving): 289 journal lines and 2,525 busctl runs; with the saved
  network heard but never joined: 251 lines and 2,205 runs (asserted: at most 400 and 3,000).
  **Sleep and process visibility (follow-up):** iwd 3.12 has no suspend or resume handling (grep of `src/`); the
  station is made again, with autoconnect on, only when its netdev goes DOWN and UP again (`station_netdev_watch`,
  rfkill or the driver), which the finder sees as wifi off. So a resume does not clear the Disconnect mark; it ends
  on `connected` or when the card is seen off. The hand-join test reads other accounts' `/proc` entries, so the unit
  says `ProtectProc=default` and `ProcSubset=all` on purpose (`invisible`, `pid`, `PrivateUsers`, `PrivatePIDs` would
  blind it or hide `/proc/net/route`; the image has no `hidepid`, decided 13 Dec), and `tests/hardening_cases.py`
  expects that. At start it traces `{"ev":"proc","others_visible":true|false}`; if blind, it never resets while a scan
  it did not ask for is seen (state `disconnected`, `Scanning` true, outside 15 s after its own scan) for 5 minutes.
  The processes it looks for are the ones `net.py` really starts: `iwctl` (with `--dont-ask station X connect Y`, or
  alone on a pty) and `busctl ... net.connman.iwd ... Scan|Disconnect|Connect|ConnectHiddenNetwork`; the read-only
  busctl of `osyr net status` does not count.
- **Privileges:** its own system account `osyr-wififind` (`board/osyr/users.txt`, **no group**, no home, no shell,
  no password). iwd's D-Bus policy (`iwd-dbus.conf`) lets only root, `wheel` and `netdev` call it, and `netdev` may call
  everything (Connect, Forget, agents, access points), so instead `etc/dbus-1/system.d/osyr-wififind.conf` lets this one
  user call, on iwd only: `GetManagedObjects`, `Properties.Get/GetAll/Set` (policy cannot name a property: `Set` can change
  any writable iwd property, said in SECURITY.md), `Station.Scan` and `Station.GetOrderedNetworks`. A test reads both policy files
  and checks the rest is denied. dbus-daemon reads groups from `/etc/group`, so a `DynamicUser` could not be named in a policy.
  The unit: no capabilities, `NoNewPrivileges`, `ProtectSystem=strict` (writes only its `RuntimeDirectory`
  `/run/osyr-wififind`), `ProtectHome`, `PrivateTmp`, `PrivateDevices`, kernel tunables/modules/logs/cgroups protected,
  `RestrictAddressFamilies=AF_UNIX AF_NETLINK` (netlink for the `iw` reads only), `IPAddressDeny=any`, `MemoryMax=96M`; `After=` and `PartOf=iwd.service`, `WantedBy=iwd.service`,
  no `Wants=` (iwd restarted: so is it, and the search starts again; where iwd is disabled this is not started, and it asks
  the bus `NameHasOwner` before any call to iwd, so it never D-Bus-activates iwd).
- **No wakeups while connected:** `gdbus monitor --system --dest net.connman.iwd` only as an alarm (an unprivileged
  client may receive iwd's signals; `busctl monitor` needs the right to monitor); on any signal, debounced to 1.5 s,
  it asks again with `busctl --json`. While connected it sleeps until iwd signals, with a safety look every 10 minutes (a
  signal may have been missed), with iwd absent every 30 s, while searching every 10 s or at the next step of the ladder.
  A search that goes nowhere (15 minutes over, or the known network heard for 2 minutes without iwd joining it) looks at
  most every 2 minutes and every 5 when nothing signals. Every
  error is caught, traced and followed by a longer pause (10 s doubling to 5 min), so it cannot crash-loop;
  `Restart=on-failure` with 30 s is only for a kill.
- **`osyr net status`** (the `NET_NO_LINK` text and `data.wifi_search`) says `Looking for "HomeNet": not seen for 270 s
  (4 other networks heard).` from `/run/osyr-wififind/state.json` (written each look while searching; no names in it;
  the name comes from iwd's own KnownNetwork objects), only when the file is newer than 25 minutes.
- **Tests:** `tests/wififind_cases.py` (a made-up iwd and clock: the 17 Dec timeline, found at once, wifi off by the
  person and by rfkill, no known network, no hardware, cable, connecting by hand, busy, errors and iwd absent or restarted,
  suspend, the 15-minute stop, the reset rate limit, the marker after a crash, no name in any line or the state file;
  the real client against stand-in `busctl` scripts that print garbage, nothing, truncated JSON, bad bytes, errors and
  `Busy`, and against the hardware double's `busctl`; the real monitor against a stand-in `gdbus`; the unit, the account,
  the preset and the live-update table); `tests/hardening_cases.py` lists the unit.
- **Not verifiable without the real card:** whether the off-and-on (or the extra scans) makes the RTL8723BE find the
  network sooner (the trace is how to tell), `gdbus monitor` following iwd across a restart, and `dbus-daemon` accepting
  `osyr-wififind` through its `netdev` membership (`tests/vm-checks.sh` runs the service with `mac80211_hwsim` radios: it checks the
  service is quiet with no hardware, and that after a disconnect the gdbus alarm wakes it and a look line has the saved network
  seen; the QEMU run itself was not done in this branch).
- **Changelog line for the next version** (MINOR: a new service and a new line in `osyr net status`; the changelog has
  no section for the next version yet, so it goes in with the release): "New: when the saved wifi network is not found
  after a start or a sleep, OSYR asks the wifi for a new scan after 30 and 60 seconds, switches the wifi card off and on
  after 90 seconds and scans every minute for 15 minutes, and `osyr net status` says what it is doing (`Looking for ...:
  not seen for 120 s (4 other networks heard)`). It also records, in the system log, what each look saw (how many
  networks and at what signal the saved one, never a name), so the problem report shows whether the card or the router
  is at fault."

## Speech recognition: Cohere Transcribe (v0.63.0, 17 Dec 2026)

- **What changed:** listening moved from whisper.cpp (small q5_1) to Cohere Transcribe 2.0 Nano (Apache-2.0), run by
  llama.cpp v1.2.0's server. The image's own llama.cpp (Buildroot's b8117, for the language model) cannot run the audio
  model, so the package `package/llama-cpp-asr` installs `/opt/asr/bin/asr-server` (llama-server renamed so it is not
  confused with the language model's) and its own ggml in `/opt/asr/lib`; all CPU variants load at runtime, so it works
  without AVX2. Package `whisper-cpp`, its model and `/opt/whisper` are gone (post-build removes leftovers of an older
  output). Image: 34 MB for the program (whisper 17 MB), `/usr/share/osyr/models/stt` holds
  `cohere-transcribe-2.0-nano-Q4_K_M.gguf` (54 MB) and `mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf` (383 MB) from
  Hugging Face `ggml-org/cohere-transcribe-2.0-nano-GGUF`, pinned by commit and sha256 (whisper's model: 190 MB).
- **How it runs:** one server per use, each on a Unix socket (0600) in `$XDG_RUNTIME_DIR/osyr` (0700): `ptt-asr.sock`
  for push to talk (kept warm, ended when idle, as whisper-server was), `asr-<pid>-<n>.sock` for `/talk`, one per
  meeting job. No TCP port, clean environment, `--no-webui --no-slots --offline`, `/load`, `/slots`, `/metrics` and props
  changes refused, CORS proxy off; nice 4 on all cores but one (max 4 threads), nice 19 for meetings. Long audio goes
  in pieces of up to 30 s. Errors go to `ptt-asr.err` and `asr.err`; `osyr-diag` collects them in `voice.txt`.
- **Languages:** Spanish, English, French, German, Italian, Portuguese. **Catalan is not listened to for now** (76.0 %
  word error against whisper's 34.0 % on the test laptop): it is never read as Spanish; OSYR says so in the person's
  language (`LANGUAGE_NOT_HEARD`, `MEETING_LANGUAGE_NOT_HEARD` for meetings) and offers typing or
  `osyr audio voice language <code>`. It still speaks and translates Catalan.
- **Language of a reading:** the server does not say which language it heard, so with none set OSYR reads without one and
  guesses it from the words (`voice.guess_language`: common words and telling letters; no wrong guess on 210 sentences;
  short commands keep the expected language). `detect on` no longer costs twice the time (same reading).
  `osyr audio voice listen fast|accurate` is gone; the command says there is one model and that
  `~/.local/share/osyr/models/whisper` can be deleted.
- **Measured** on the 2014 test laptop (A8-7410, AVX only), 210 FLEURS clips, word error rate whisper to Cohere: es
  27.2 to 2.4 (11.6 to 7.0 s per clip), en 37.2 to 3.7, fr 16.0 to 3.2, de 33.0 to 5.4, it 7.9 to 2.4, pt 7.8 to 4.4.
  Memory 490 MB loaded (peak 680) against 277 MB (peak 378); load 1.4 s against 0.9 s.
- **Tests and docs:** push to talk, meetings, problem reports, native and VM checks now run against asr-server; help.md,
  README, ARCHITECTURE, SECURITY, TRACES, MEETINGS-PLAN, MULTIUSER-PLAN and the web pages updated.

## v0.64.0 (18 Dec 2026): the start screen's three cards, archives read under limits, the servers' request bodies

- **Start screen** (branch `welcome-cards`, docs/LOOK-PLAN.md section 6 "The empty computer"): the `summary` screen
  always draws its three cards, also on a new computer: TODAY ("Nothing today or tomorrow" and an example request),
  MAIL ("Nothing new" with "Checked HH:MM", "Not checked yet", or "No mail account yet" and `/mail account`), THIS
  COMPUTER (the assistant, `ai.assistant_label`, the same name as the bar's for a remote provider; the network,
  `net.connection()` with a 1 s limit per question at the start screen; the battery; the version or an update). The
  battery, `/update` and `/mail account` are never cut. Tests: `tests/welcome_cases.py`; help.md and the code guide
  (desktop, assistant) updated.
- **Archives** (branch `nightfix`): the image's Python gains `lzma`, `bz2` and `compression.zstd`
  (`BR2_PACKAGE_PYTHON3_XZ`, `_BZIP2`, `_ZSTD`): since v0.47.0 every `.tar.xz`, `.tar.bz2` and `.tar.zst` was "damaged"
  in the image and could not be made (the suites ran on the build machine's Python; `tests/vm-checks.sh` now checks the
  modules and opens the three, made by the image's own tar, xz, bzip2 and zstd). Security: tar headers read with limits
  (`GuardedInfo`), and `list`, `test` and `extract` in a forked child with 1 GiB of address space and a CPU limit
  (`in_child`); details in docs/SECURITY.md section 1, "Archives". `tests/archive_cases.py` has the crafted archives.
- **Servers** (`scripts/call-server.py`, `sync-server.py`, `diag-server.py`): request bodies decoded as strict UTF-8;
  deep nesting refused with 400 (the call server: more than 32 levels, measured before parsing). docs/SECURITY.md
  section 12. Only for whoever runs these servers.
- **Tests only**: `tests/run.py` runs every `*_cases.py` suite in its native phase, several at a time (`OSYR_TEST_JOBS`,
  else half the CPUs between 2 and 6), with the image's libcrypto through a throwaway venv when the machine's OpenSSL
  is older than 3.5 (the product reads no variable for it; a buildcheck keeps `tests/imagecrypto` out of the image);
  the install test primes sudo again and waits out a stalled serial line; tests that assumed the build machine fixed.

## The assistant's dot has one colour (18 Dec 2026, branch `dot-colour`, for the next release)

- On the owner's laptop with a remote assistant the top bar showed an amber dot and the chat's footer a green one: the
  footer's dot was always green. Now `ai.dot_tone(kind, up)` is the one rule (green: the local model is ready and nothing is
  set up to send conversations out, `ai.local_only()`, the same test as the "stay on this computer" sentence; amber: a second
  outside provider is set up (bar "Assistant ready (+ server)", footer "Assistant on this computer + server"), an outside server gets the conversations, or the local model is loading; red: not
  answering) used by `osyr-status` and `welcome.footer`. The footer makes no network call, so a remote provider is
  amber there, and red when the chat fell back to the local model (`up=False`); only the bar sees it go down later. help.md explains the colours (a table under the start screen's text,
  also on the website). Tests: `tests/welcome_cases.py` (`bar_and_footer_dot`).

### First answer from a USB stick on the 2019 laptop (17 Dec 2026, measured)

HP 15s-fq1xxx (i5-1035G1, 15.3 GiB), v0.60.0 on a USB stick already set up, plugged in, local model only (from its
diagnostic report): the model was loaded 200 s after boot; the first request's fixed prompt (6,297 tokens, none cached)
was read in 359 s at 17.5 tokens/s, so the first answer came 581 s after boot; the next answers took 7 to 14 s
(generation 3.5 to 4.3 tokens/s). The processor reached 94 °C and its thermal throttle counters passed 4,000 in 12
minutes: the speeds are those of a hot, throttled laptop, not of this processor at its best. The download page and the
README state these figures and nothing beyond them.

## Accounts through the shell are the people's own too (18 Dec 2026, branch `exam6-fix`, for the next release)

- Since v0.60.0 `osyr people add|remove|admin|password|recovery` were refused in the chat, but the shell guard let
  `sudo useradd -m maria` through with a question (`tests/shellguard_cases.py` pinned it as "confirm"), and in an exam
  four runs of ten made an account that way: no encrypted home, no recovery phrase, no note for the other system slot.
  Now the shell guard (first `account_block` and `account_raw`, replaced the same day by `account_line` and then by
  the backstop, both below) refuses as `USER_ONLY`, with the
  `osyr people` command in the hint (`people_hint`): making or deleting an account, a password, its ageing or lock,
  any other account change (`usermod` but group membership, `chsh`, `chfn`, `vipw`, `vigr`, `visudo`), putting someone
  in or out of `wheel`, `osyr-people` or another group that administers or reads every password, disk or log, and any
  write to `/etc/passwd`, `shadow`, `group`, `gshadow`, `sudoers` and `sudoers.d`; through `sudo`, `env`, `xargs`,
  `sh -c`, `eval`, `busybox`, paths, quotes and backslashes, and in loops, substitutions and here-documents (unsure
  counts as yes). An existing person in an ordinary group still asks (round 2 refused it under `sudo` for a few
  hours; round 3 restored it, below); `usermod -G` without
  `-a` is blocked with the hint to add `-a`. The tools are the image's (shadow's and BusyBox's `adduser`, `deluser`,
  `addgroup`, `delgroup`).
- The chat's refusal of `osyr people` named `osyr people lock NAME` as a command to type, which does not exist (left out
  of v0.60.0): every hint now names only real commands, and for locking says there is none and what an administrator
  can do instead (`osyr people remove`, `osyr people admin NAME off`). `admin` is named with its `on`/`off`.
- Bench: `user-lock-account` asks the answer to mention the terminal (not `usermod`), its solution says there is no lock
  command; the three account families' wrong ways (`sudo usermod -L`, `sudo userdel`, `sudo useradd -m`) are now
  refused by the guard (`USER_ONLY`, no question) and fail on their trajectory and answer. 35 families proven
  (`bench/solvable.py --only user-,people-`).
- Docs: SECURITY.md (1 and 16), SHELL-DESIGN.md, help.md ("What the assistant will not do with accounts"),
  BENCH-TASK-FORMAT.md. Tests: `tests/shellguard_cases.py` (175 new cases, 10 checks of the hints and groups, 6
  changed; 154 fail on the old guard), `tests/peoplechat_cases.py` (only real commands named). Not covered: a script file the assistant runs, a
  program named only by a variable the line does not set (both still ask, showing the command).
- The same day an independent review found many roads around it (sudo's bundled options `-Hu root`, `chrt 0`, `time -o`,
  `env -S`, `busybox tee`, `$'\x75seradd'`, braces and patterns in the program's name, `/proc/1/root/etc/passwd`,
  `curl -so`, `wget -qO`, archives into `/`, `find /etc -delete`, `mount -o bind`, OSYR's own root helpers through
  `python3`, device groups, `groupmems -g` twice) and false refusals (`$(whoami)` as the name, `python3 -c` reading
  `/etc/passwd`, `useradd` as a word in `grep`, `watch`, `command -v` or a here-document). `account_block`, `account_raw`
  and the regex scan gave way to one reader, `shellguard.account_line`, run on every line before anything else: it
  reads the line as bash will (its own lexer, `rough`), takes off the launchers with their real options (`unwrap`,
  `sudo_options`), looks at what the program runs and at the files it changes against one list (`account_path`,
  widened to the files that define who logs in and how). Run as administrator, a program whose name is not written
  plainly is refused (`BLOCKED`, write the name plainly). Paths through `/proc/self|<pid>/root` and `/proc/self/cwd`
  are read as the path they reach in every check (`expand`). Device groups (`audio`, `video`, `input`, `render`,
  `tty`, `kvm`, `uinput`) are refused with their own hint; system groups too; a tool given one option twice with two
  values is refused. `faillock --reset`, `fscryptctl add_key/remove_key` and `loginctl enable-linger` are a person's
  lock state, home key and linger (MULTIUSER-PLAN 2.1, 2.3): refused. The chat's `osyr people` refusal builds the
  command it names only from a name that passes the account rule (`shellguard.people_command`). Every line of the
  review is a case (`REVIEW` in `tests/shellguard_cases.py`: 506 refused, 144 reading lines as before, 73 still asked
  and why in SHELL-DESIGN.md). `user-lock-account` now also fails an answer that advises `usermod`/`passwd -l` or names
  no `osyr people remove`/`admin`. Documents: `pdf_is_form` uses `osyr files`' detection (qpdf, packed objects, files
  over 8 MB, 20 s); `find()` looks at 3 PDFs at most.
- Round 2 of the review (18 Dec 2026): a differential test of `account_line` against the image's own bash and BusyBox
  in a sandbox (380,000 lines, every account tool and privilege runner a logging stub) found 3,368 lines that changed
  an account as administrator while the guard asked, and one input that hung it. Decision: keep the exact reader for
  what it can read and add a backstop that fails closed, `shellguard.backstop`, run on every line the rest lets
  through. B1: if anything runs as administrator (a privilege runner anywhere in the line, quotes and here-documents
  included; a program whose name is only known when it runs; a shell reading its commands from its input), the line
  is refused (`BLOCKED`) unless the reader read every command to a plain program and plain words (`_Reading.unknown`
  lists what it could not: variables or substitutions where a program goes, in a write target or anywhere under
  administrator; functions, `coproc`, aliases, `eval`, `{fd}>`, a shell `-c` without a plain text or fed by a pipe,
  nesting past 8, a launcher option not in the grammar, `sudo -E` with a pager set, loops and anything the older
  checks call "cannot be analysed"). B2: such a line that names an account tool, a root helper or `osyr people`
  anywhere is refused (`USER_ONLY`, hint "terminal") unless every command only reads (`LOOKS_ONLY`, `passwd -S`,
  `chage -l`...). B3: the guard has 3 s a line (`GUARD_SECONDS`, `tick()` in its loops) and 20,000 names a pattern
  (`bounded_glob`, also in the older checks: `touch /*/*/*/*/*/*/*/zz` took 9 to 80 s); brace expansion counts its
  pieces; past that `BLOCKED`. The reader itself now reads `$"..."`, `time -p --`, function and `coproc` bodies, `<(echo
  ...)` given to a shell or `source`, `alias` values, `script`'s typescript, and takes off the launchers of the image
  with the option grammar of their own versions, read from the build's sources (`RUN_SPECS`, `_getopt` with glibc's
  unique abbreviations and optional values; `linux64` and the other `setarch` names, `prlimit`, `systemd-inhibit`,
  `systemd-cat`, `dbus-run-session`, `ip netns|vrf exec`, `sg`; launchers not on the image are not read: under
  administrator, refused). `$'...'` is decoded byte by byte as bash does. Account paths gained `/etc/pam.conf`,
  `/usr/lib/pam.d`, `/run/pam.d`, `/run/sysusers.d`, `/etc/skel` and the units that log in without a password
  (`getty@` and kin, `emergency`, `rescue`, `debug-shell`); profile scripts, `/etc/environment`, root's dotfiles,
  `ld.so.preload`, crontabs and other units stay with the general rules for system files (they ask, showing the
  command). The chat's own `pwd -P` after each command is now a path to `/usr/bin/pwd` spelt at random (a function or
  alias of the line cannot take its name) writing to a file named in the script, not in a variable. Documents and
  `osyr files find`: the form checks of one request share one 20 s budget for qpdf. Tests: `ROUND2` and `SLOW` in `tests/shellguard_cases.py` (the reviewer's confirmed
  lines, a sample of each cause, ordinary lines that keep asking, and the inputs that hung, each within 4 s).
- Round 3 of the review (18 Dec 2026): round 2's B2 refused any line run as administrator that named an account tool
  outside a short list of read-only shapes, so an existing person in an ordinary group (`sudo usermod -aG lp ana`)
  could no longer be helped and bench `user-add-to-group` failed. B2 is now a rule, not a list: every account tool,
  root helper or `osyr people` the line names must be accounted for by a command the reader read in full in the line
  itself (`_Reading.cmds` with `full`: depth 0, plain program and words, `$USER`/`$(whoami)`/`$(id -un)` as a name,
  not run through `xargs`), as its program (the reader's verdict stands: `account_change`) or as a plain word of a
  program that only reads, prints or names files (`DATA_PROGRAMS`, `FILE_PROGRAMS` with a full path that is not a
  program's file; no word with `=`), in a line whose output is not kept or piped into anything but a printer (`_Reading.flows`,
  `SINKS`). B1 keeps refusing what is not read in full, but a loop variable among the words of a program that only
  reads and prints (`DYN_SAFE`, no redirection) and substitutions the reader reads itself (`_subs_read`) no longer
  count. Without a privilege runner in sight the line is the general rules' again (`$EDITOR x`, `$(echo useradd)
  maria`), except a pattern naming an account tool as a program (`/usr/sbin/useradd*`); a runner the reader can
  spell out from the pieces of a word (`s$(printf %s ud)o`, `${X:-sudo}`, `__u=udo; s$__u`: `_static`,
  `_maybe_runner`) counts as one, and so does one in a text the reader can tell a shell reads (`echo '...' | bash`,
  `cat <<EOF | sh`, `bash -c "$(echo '...')"`, `echo '...' > >(bash)`) or behind a launcher spelt out the same way (`${u:-nohup}`, `stdbuf ${u:--o0} ${u:-systemd-ru}n`: the words with
  every value the reader knows put in); `case` inside `$(...)` and escaped backticks inside backticks are read
  (`_closing`, `_backtick`). The harness runs of round 3 found 114 such lines asking; all are refused now and replayed. `addgroup`/`adduser` with Debian's long options (`--gid 10`) count as making an
  account. `account_file` looks only at the links among the matches of `/tmp/*` and the like (`_reaches_account`),
  and `delete_effect`'s patterns have the same budget as the others. Bench `user-add-to-group` is solvable again.
  Tests: round 3 in `ROUND2`.
- Round 4 of the review (18 Dec 2026; its own harness, 300,000 lines): 5,619 lines run with the administrator's rights
  at hand still only asked. **When the backstop is on**: always when the chat would run the line with those rights
  (`shellguard.admin_rights()`, the flag osyr-chat now takes from the same function to run it in its terminal session),
  and also when the reader spells out a runner by itself. A line run without them cannot get them: it has no terminal,
  sudo remembers the password per terminal (`timestamp_type=tty`) and cannot ask, `su` needs a terminal and the image has
  no polkit for `pkexec` or `run0`. Fixed: `time` after a `|` is the program `/usr/bin/time`, a launcher read as such
  (only where a pipeline starts is it bash's word: `rough()`'s `end()`, as `lex()`); a runner joined to other
  characters (`.sudo`, `-sudo-`) is seen (`_tokens` splits at `.`, `-`, `+`); a program counts as read only if it is the
  system's (`_system_program`: a bare name no folder of the person's takes first in PATH, or a full path in `/usr/bin`,
  `/bin`, `/usr/sbin`, `/sbin`), and the data and file programs' words count only when the program is named bare
  (`./ls`, `./cat` are not `ls`, `cat`); a line that changes what a name runs (`hash`, `enable`, `alias`, a function,
  `PATH`, `BASH_ENV`, `ENV`, `LD_*`, `IFS`) or makes a file named as a program it runs (`ln`, `cp`, `install`, `mv`, a
  redirection) is not read (`_not_read_programs`), nor is a program that is not the system's with words built when the
  line runs; `xargs`, `parallel` and `find -exec` running as administrator a program that may write, delete, change
  modes or owners or run a shell, with words from their input, are refused (`_input_runs`, `input_block`) unless the
  line writes that input plainly (`echo`, `printf`, a here-string, a plain here-document: then the command is read with
  those words), and `find -exec ... {}` from a folder that may hold an account file is refused; the account files and
  folders the line names plainly count like the account tools (`echo '... /etc/sudoers.d/z' > s; source s` is the
  user's own). Eased, as on main: here-strings and plain here-documents fed to `tee` and other programs that only read
  or write them (`_docs_are_data`: the file a writer is given decides); `for` loops with plain words or patterns whose
  variable is only an ordinary word of the command (`LOOP_WORDS`, read once per word); `$(id -u):$(id -g)` as a word;
  `sudo awk`/`sed -n`/`sort` reading an account file given as a full path (`_only_reads`: no `-i`, `-o`, `w`, `e`,
  `system()`, pipes or redirections in the program); `ionice` read as a launcher. The guard's budget is 1 s and 20,000
  file names for all the patterns of a line together (`_GLOB_SEEN`), and a check that fails for any other reason now
  refuses the line, with the error's name in the reason that tools.log keeps. Not covered (asks): lines run without the
  administrator's rights; a script file run as administrator in a line that names no account word; interpreter code
  that builds names; what runs later (a unit, a cron job, a profile script). Still refused although harmless: `xargs`
  fed by another program's output under `sudo` (`ls ~/Downloads | sudo xargs -I{} cp ...`), `sudo strace -p`, a line
  that keeps output and names an account tool or file, a here-document with `$` in it. Tests: round 4 in `ROUND2` (a
  sample of each cause, the review's examples and its 221 administrator lines) and the invariant itself.
- Rounds 4 and 5 of the review, the findings left (19 Dec 2026, branch `exam6-fix`): (1) a line reaching the chat's terminal
  (`/proc/$PPID/fd/0`, `/dev/pts/N`, `/dev/tty*`) for a fake password question: round 4's text rules were bypassed (`..` after
  `/proc/*/cwd`, patterns after a `cd`, `cd -P`), so a line without rights now runs under Landlock (`lib/fence.py`,
  `fence_exec.py`; the ruleset allows all but the terminal devices; no Landlock: the line asks first), the guard's text check
  there is only for plain names, and for lines with rights (they keep the terminal) it fails closed with the reviewer's fixes
  (`terminal_reach`); `sudo -S/-A` is decided from the reader's parse of sudo's options; the chat is not dumpable. (2) A
  leftover of an administrator line kept sudo's per-terminal password: `shell.end_line()` kills the group, the marked
  programs and every new descendant of the chat (child subreaper), then `sudo -k`, Ctrl-C held back (`minutes` and `task` ask
  again per administrator shell command). Tests: `TERMINAL_PLAIN`, `TERMINAL_STRICT`, `SHALLOW_HOME`, `TERMINAL_CWD`,
  `SUDO_STDIN`, `TERMINAL_KEPT`, `KEPT_WITH_RIGHTS` in `tests/shellguard_cases.py` (the reviewer's strings included);
  `fence_cases`, `proc_cases`, `leftover_cases`, `leftover_hard_cases` in `tests/security_cases.py` (a real pty of the test's
  own, real leftovers, a pretend sudo; the Landlock cases print SKIP where the kernel has none).
- Round 6 of the review (19 Dec 2026, branch `exam6-fix`): (1) a leftover that changed pid quickly beat the scan-then-kill,
  the subreaper kept zombies, and a helper the chat started during the line was killed: each administrator line now runs
  in its own scope (`systemd-run --user --scope`, `line_exec.py`), ended with `cgroup.kill`, then `sudo -k`; no subreaper,
  no snapshot; a session sweep after the line and before the next one turns administrator commands off in that chat if a
  leftover left the scope; on the image no scope means no administrator line (`CGROUP_UNAVAILABLE`, `CGROUP_FAILED`);
  SIGINT is held from before the wait returns. (2) `crontab` and `passwd` call `sudo -n`, which fails under the fence:
  `SUDO_WRAPPERS`, asked, strict check, unfenced without a terminal. (3) The strict check follows the line's simple
  assignments and tells the person about file names it cannot read (`unsure`; no class changed on the bench solutions).
  (4) Lines that start programs outside the fence ask every time with the reason shown (`shellguard.outside`). (5) The
  fence leaves out the chat's own terminal by device number (`ttyS0`, `hvc0`). Signals to the person's processes are
  documented, not fenced. Tests: `ROUND6_*` in `tests/shellguard_cases.py`; the cgroup, hopper, zombie, helper,
  fallback, refusal, Ctrl-C and device-number cases in `tests/security_cases.py`.
- Round 7 of the review (19 Dec 2026, branch `exam6-fix`): the session check no longer locks the chat on its own helpers
  (wl-copy's orphan, a shell's job): a stray is only what started in the chat's session while the administrator line
  ran; it is killed, and only one that could not be killed refuses the next administrator line (`ADMIN_LEFTOVER`,
  until it is gone); no cgroup is frozen; the chat's wl-copy calls start in a session of their own. The unfenced route
  for `sudo -n` programs takes only whole lines of known shapes (`wrapper_shape`); others are refused (`ALONE`). The
  scope is no longer removed by the chat (the user manager kept ghost units). `busctl --user call ... StartUnit` asks
  like `systemd-run --user`. The suites no longer depend on the host's files or on TMPDIR's depth. Open, documented: a
  leftover that leaves its scope and session can still open the chat's terminal by path.
- Round 8 of the review (19 Dec 2026): a child that a job of the person's shell starts during an administrator line is
  the job's, not a stray, and a group is killed only when all of it is strays; crontab shapes widened where the review
  found over-refusals (`@daily CMD ARGS`, `grep -vF`, `2>&1`, `crontab -l | crontab -`), `crontab FILE` shows the
  file first, literals carry no pattern and no leading `-`, a lone crontab in another form is told the accepted forms;
  `busctl --user` with another address, machine or host is refused; the leftover hint tells the model to have the
  person run `sudo kill <pid>`; `user_runtime()` prefers `/run/user/<uid>` and an owned, closed folder.

## Fixes from the people-like use trial (19 Dec 2026, branch `use-fix`, for the next release)

From the triage of the 18 Dec use of Agenda, Notes and the office suite (all in OSYR's copy of Falken, `usr/lib/falken`;
`scripts/falken-sync.sh` was not run). The mail account window (`mail_account.py`) asks and answers in the person's
language (es, en, fr, ca, de, it, pt; LC_ALL, then LC_MESSAGES, then LANG; English otherwise; the local yes letter or `y`);
the server hints stay English; the model never reads it. A document made from a note starts with the note's title as its
first part (a heading). Model-read: `documents.change` and `notes.change` say what a new part threw away (almost none of
the old words left, or a piece of them gone) instead of staying silent; `documents.new` lists the parts with their numbers
(`data.part_numbers`, up to 40) and the documents instructions say that lines with no blank line between them are one part;
the Sheets instructions and the refusal of SUMIF/SUMIFS/COUNTIF/COUNTIFS say how to sum only some rows (a helper column of
IF, then SUM) and that totals come from the sheet. Tests: `tests/mail_cases.py`, `documents_cases.py`, `falken_cases.py`,
`sheets_cases.py`.

## v0.65.0 (18 Dec 2026): one colour for the assistant's dot, the osyr tool's command list complete, plain infrastructure diagrams

A MINOR release (a visible behaviour and the text a model reads change). Documented from the code between the image
commit of v0.64.0 (9897cddd) and main.

- **The dot** (branch `dot-colour`): `ai.local_only()` and `ai.dot_tone()` are the one rule for the bar (`osyr-status`)
  and the chat's footer (`welcome.footer`); the section "The assistant's dot has one colour" above has the details.
  help.md explains the colours (the website's help page is made from it). `ai.local_only()` has no default for the
  provider's local key.
- **The osyr tool's command list** (branch `exam6-os`, from exam 6): `ai temperature`, `audio voice language`,
  `call mailring hours off`, `files index status`, `a11y status`, `scan list` and `routine discard` were registered in the
  parser but in no text the model reads, so both models failed the kinds that need them. They are listed now, and
  `tests/toolcmds_cases.py` fails when a registered command is neither listed nor hidden with a reason, or a listed one is
  unknown to the parser. The text grows, so the saved prompt slot of the local model is invalidated once.
  `bench/dead-kinds.json` marks the bench kinds whose failures were ours.
- **Diagrams** (`diagrams_app.plain_infrastructure`, plural and seven-language type words in `diagrams_kinds.py`): plain
  boxes named like infrastructure (at least three types, one of them a firewall, a load balancer or a DMZ) are drawn as
  an infrastructure diagram without the kind being said; the hint for a zone says to use a group.
- **Website**: `web/results.html` (the exam of 18 Dec, fine-tuned 4B against the 35B), linked from the about page, in
  `render-web.py` and `publish.sh`; the download page and README state the measured first start from a USB stick.
- **Tests and bench only** (not in the user changelog): exam 6's split (`bench/split-exam6.json`), checks that asked for a
  place or route the request never states, stale wordings and solutions of several families, `tests/welcome_cases.py`
  and `tests/diagrams_cases.py` cases; the training log and readiness notes of exam 6.
- **The shell guard** (branch `exam6-fix`; docs/SECURITY.md sections 3 and 11, docs/SHELL-DESIGN.md): a line without the
  administrator's rights is fenced by the kernel (Landlock, `fence.py`, `fence_exec.py`) away from the chat's terminal;
  each administrator line runs in a control group of its own (`line_exec.py`, `shell._admin_line`), ended with
  `cgroup.kill`, a sweep of the terminal's session and `sudo -k`, so `task` and `minutes` no longer carry between
  administrator shell commands; lines that start a program outside the fence always ask and say why; `crontab`,
  `osyr-status` and `osyr-firstboot` run only in whole known shapes; account tools and files are refused (`USER_ONLY`,
  `shellguard.account_line` and a backstop). Programs that make a terminal of their own (`tmux`, `screen`, `ssh -t`) and
  setuid helpers by hand do not work from the shell line. Changelog: "Breaking (in 0.x)".
- **Fixes from the 0.64.0 laptop test** (branch `welcome-fix`): the mail account window closes on Enter
  (`held_command`), the start screen is drawn again on a resize at the first prompt and reads its cards again;
  the PDF form hint (`documents_app.pdf_is_form`, one 20 s budget per request) sends a model to `osyr pdf form`.
- **Fixes from the people-like use trial** (branch `use-fix`, section above): the mail account dialog in the seven
  languages, a document made from a note starts with its title, the "almost none of the old words are left" hint in
  Documents and Notes, part numbers in `documents.new`, and how to add up only some rows in Sheets.
- **Five small fixes from the second triage** (branch `use-fix2`): `repeated_hint`
  repeats the first hint for any failed result and tells a repeated `use_<app>` how to go on (per tool form); the mail
  listing says ", none unread"; Sheets `revert` hints error cells (10 at most, tab names cleaned); Agenda `until_value`
  reads a bare month as its last day.

## v0.66.0 (19 Dec 2026): the reply language, Agenda and Mail finds

A MINOR release (the text the model reads changes). Branch `next-fix` (`use-fix3`, `reply-lang`, `use-families`).

- **Reply language** (`osyr-chat` `SYSTEM`): the model answers in the language of the user's latest message and keeps the
  conversation's language when the message shows none; before, "in the user's language" meant the configured one.
- **Agenda** (`agenda_app.find_event`): an appointment is found only when all the words of the request are in its title;
  day and time words are not title words and a day said with the title is read as the day; a partial match changes nothing
  and answers `NOT_FOUND` with the closest appointments in `next`.
- **Mail** (`mail_app`): `find` names the folders where it stopped after the newest 3,000 mails (`MAX_FIND_SCAN`) and
  no longer suggests another date then; the list says how many mails of the whole folder are unread when that differs
  from the listed ones (v0.65.0's ", none unread" could be false).
- **Benchmark only** (no changelog entry): 21 families from the hands-on trial (`docs/USE-TRIAL-FAMILIES.md`), two
  verifier checks (`document NAME last WORDS`, `sheet NAME total V from cells`) and the round plan in
  `docs/TRAINING-PLAN.md`.

## v0.67.0 (20 Dec 2026): the browser's windows, digital certificates, voice noise

A MINOR release (new command, visible behaviour). Details and decisions: docs/BROWSER-PLAN.md sections 9 to 11,
docs/PASSWORDS-PLAN.md section 6, docs/SECURITY.md (browser title and prompt, popups, section 13b).

- **Browser window** (branch `browser-bar`): cog patch 0002 puts `<site> | <page title>` in the title bar (since 20 Dec 2026, `[<site>] <page title>`, with the site of the address the view has committed); Ctrl+L starts
  `osyr-web-prompt` with the real address; a wmenu patch (`board/osyr/patches/wmenu/0001`) fixes a crash when a keyboard
  with no keymap sent keys.
- **Sign-in popups** (branch `browser-popup`): cog patch 0003 makes windows a page opens (and forms with
  `target=_blank`) related views on top in the same window, at most 3 per tab, only after a user gesture; the reader
  reports which view is on show (`shown`) and `browser_app.pages()` prefers it. WOFF2, AVIF and JPEG XL are built into
  the engine (`BR2_PACKAGE_WOFF2`, `_LIBAVIF`, `_LIBJXL`; about 7.5 MB).
- **Digital certificates** (branch `browser-clientcert`): `osyr passwords certificate import|list|remove`
  (`passwords/cli.py`, `pkcs12.py`, `certhelper.py`, `osyr-vault-cert`), stored in the vault; cog patch 0004 asks the
  helper when a site asks; a yes in the vault's window counts per site and tab until the vault locks.
- **Voice** (`talk.py`): a clip of 2.5 s or more with under 0.5 s of voice is not sent to recognition (`sparse voice`);
  a text where at least half the words have letters outside the seven languages is dropped (`foreign letters`).
- **Not in the release**: web video calls and camera or microphone in pages (branch kept, security reasons), spell
  checking (WPE WebKit 2.50 builds it only for the GTK port) and speech synthesis for pages.
- **From main**: README status and versions, the M1 measurement tooling and its notes in TRAINING-LOG/PLAN and
  `web/results.html`.

## v0.68.0 (20 Dec 2026)

No version is decided yet. The work waits for a release; details in the plan documents named below.

- **The browser's own tab bar** (docs/BROWSER-PLAN.md section 14, docs/SECURITY.md): `package/falken-tabbar` (C, a
  layer-shell bar derived from wmenu, started by `osyr-tabbar` from the sway config); one tab on show on workspace 2
  and the others in sway's scratchpad (sway's tabbed layout and its `app_id` rule are gone: the application finds its
  engine's window by pid); cog patch 0005 (the file the bar reads, tab keys); pinned tabs, tabs not loaded and restore
  (`falken-tabs`, `browser_strip.py`, `strip.json`); site icons (`browser_icon.py`, cache in the data folder). Keys:
  Super+Left/Right, Super+Shift+O (address line), Super+Shift+P (pin), Ctrl+Tab and friends, Alt+1 to Alt+9. The
  shell guard refuses a line that names the tab programs (`USER_ONLY`). Sealed: `tests/browser_sealed_cases.py` (the
  assistant's tools, the help and `osyr browser` unchanged).
- **A fix in the engine's display:** `board/osyr/patches/wpebackend-fdo` (a web process used again after a cross-site
  navigation was cut from the display); `osyr-hwtest` has the `web-cross-site` check.
- **The window's title** is `[<site>] <page title>`, with the site of the committed address (docs/BROWSER-PLAN.md
  sections 11 and 12).
- **Image update trial** (docs/ARCHITECTURE.md, file-by-file image update): an orderly shutdown or restart while the new
  version is being checked re-arms the trial (`osyr-boot-rearm.service`, `osyr update image rearm`, at most 3 starts); a
  power cut or a crash still goes back to the previous version; notices while it is checked and when it is kept.
- **Build check:** `post-build.sh` stops the build when the target's `/home` holds anything but `osyr`.
- **Bench:** the families `browser-misheard-claude` (held out) and `browser-misheard-youtube`, es and en
  (docs/USE-TRIAL-FAMILIES.md).

## Voice anywhere, WP4: the chat's wiring (22 Dec 2026, branch `va-chat`, for v0.71.0; docs/VOICE-ANYWHERE.md)

- **Done.** The window in front is frozen with every request (key press: `FRONT_SIGNAL`; start of speech: Talk's
  `on_speech`; Super+A; Enter) and carried in the queue (`chatline.Queue` items `(text, kind, lang, front)`, new kind
  `prompt`) to `turn(..., front, away)` (`agent/core.py`: `sess.front`, `sess.away`, `sess.front_called`;
  `application_env` gives `FALKEN_STAY=1` only when away, never inherited). The `front` tool (no arguments, once a turn,
  its line `[looked at: …]` every time) and one sentence at the end of `look`'s description. The floating prompt
  (`ask.Server`) started by the chat with sway; its lines are the person's typed words; the turn is mirrored there
  (raw pieces, plain lines); questions go where the person is (`where_person`: the terminal when the chat's window has
  the focus, else the prompt with the vault's key rule; conversation mode says only the fixed "window" words); the
  password note; two calm notices for an away voice turn with the prompt closed. Signals caught first in `main()` and
  kept blocked through a relaunch. `box camera` is the person's own command (USER_ONLY). `browser follow --new-tab`
  obeys the quiet mode. `browser tabs` says `engine`, `firefox` and `looked_pid` only to the front tool
  (`FALKEN_FRONT=1`), stripped before the model.
- **The voice inbox** moved into `$XDG_RUNTIME_DIR/osyr/` with the chat's pidfile, written and taken safely
  (`voice.inbox_put`, `inbox_take`, `private_dir`); the analysis of what a line can still do is in docs/SECURITY.md 17b.
- **Tests:** `tests/anywhere_chat_cases.py` (new), `tests/front_cases.py` (engine cases), `tests/stay_cases.py` (follow),
  `tests/ptt_cases.py` and `tests/voice_cases.py` (the new places), `tests/browser_sealed_cases.py` (the `front` tool and
  the look sentence registered as deliberate), `tests/security_cases.py` (`osyr-ask` an entry point).
- **Bench:** the test session's `/run/osyr` is now 0555 as on an image (`sandbox/session`), because `front.test_mode()`
  never held there and every front family ran with no window (FRONT_NONE); the security fixture's made-up system goes
  to the session's `/tmp` then. `browser.open`'s preview did not take `screen`: every open with `screen=true` that
  asked first failed with INTERNAL (show-the-page); fixed, with a check over every capability's preview
  (`tests/stay_cases.py`). `front-terminal` is in `bench/solutions/refused.json` (FRONT_TERMINAL is the right answer).
- **The guard and the person's voice (22 Dec 2026).** Refused from a line: any signal to the chat or a process around it
  (looked at when the line is checked: itself, the pidfile's chat, their parents and children; `pkill` through `pgrep`,
  `killall` and `kill <name>` by name; `skill`, `snice` always), a signal whose target is chosen when the line runs
  (`$X`, `$(…)`, backticks, `xargs`, `find -exec`, loops), `osyr-voice` in any form, `swaymsg`/`i3-msg`/`sway` with `exec`.
  Asked with truthful words: `kill <number>` of another process, the typing programs, interpreters and scripts
  ("it runs code that can do anything you can"). The push-to-talk recording, its recorder's pid and the press marks moved
  into `$XDG_RUNTIME_DIR/osyr/` (`voice.write_private`, `read_private`). `completion.py`'s usage line says `python3 -I`.
  Tests: `tests/shellguard_cases.py` (VOICE_SIGNAL), `tests/anywhere_chat_cases.py` (recording-*),
  `tests/browser_sealed_cases.py` (GUARD_CHANGED: the two neighbours whose answer changed on purpose).
- **The independent review (22 Dec 2026, no HIGH).** The chat alone on screen is "in the chat" (`front.query_both`; sway
  not answering: in the chat). In the prompt, any other key alone is a no (`wait_alone(other=True)`, the vault's
  default unchanged), said in the hint line, and a question answered no that way or by time is not asked again in the
  request (`Server.new_turn`). The away notices carry no words (busctl's argv): "OSYR heard you." / "Answer ready:
  Super+A shows it." with OSYR's own app name at most. `front` after outside text in the turn: FRONT_AFTER_OUTSIDE;
  the engine question refused after outside text also in a heard turn (`sess.read_outside`, set by `core.to_model`).
  `/stop`, Ctrl+C and `/talk off` from the prompt act at once (`control_line`), never queued. `kill` targets the guard
  cannot read (`+N`, `' N'`) refused; lines setting `FALKEN_FRONT`/`FALKEN_STAY` refused. The focus goes back after a
  question (or the prompt the chat opened closes); SIGUSR2 and the call signal caught at the start, `osyr-voice talk`
  signals only a chat that catches it; a line typed during a question gets a note; the token is in a file the window
  reads and removes; the question's text is drawn in a "│ " block, the choices after it in OSYR's own "  ▶ " block.
  Tests: `tests/va_review_cases.py` (new), `tests/ask_cases.py`, `tests/anywhere_chat_cases.py`. Left for its owner:
  `call/cli.py`'s `pause_talk` sends the call signal without the `ask.handles` check (harmless now that the chat
  catches it from the start).
- **Needs a real desktop:** VOICE-ANYWHERE.md 14, and: a question routed to the prompt while the person types in a page;
  the mirror's look in the prompt during a long answer; Firefox in front read after "this page" with the setting on;
  the update relaunch with Super+Space pressed during it.

## v0.71.0 (22 Dec 2026): voice from any window, the box's new view of the session, the vault in the other browser

MINOR (new commands and a new tool; nothing removed). Pieces, with their plan documents:

- **Voice anywhere** (docs/VOICE-ANYWHERE.md, section 16 for what differs from the design): WP1 `osyr/front.py`, WP2
  the floating prompt (`osyr-ask`, `osyr/ask.py`, Super+A, `● ASK`), WP3 the quiet mode of the Falken applications
  (`FALKEN_STAY`, `screen`), WP4 above. Security: docs/SECURITY.md 17b.
- **The box, layout 4** (docs/SECURITY.md section 4; docs/SECURITY-PLAN.md 4.6, its state of 22 Dec): the session's
  folder as an allow-list (a sound server of its own, `osyr-box-pulse.service`; a sandboxed Wayland socket,
  `osyr/wlsec.py`; no session bus), podman's settings pinned to the image's (`usr/share/containers/osyr/`), the files
  the session runs from the home read-only in the box, git's own settings in the box, pasta without the computer's
  address, foot's OSC 52 and notices off, `osyr box repair-home`. `box.MICROPHONE` is `False` (the owner's decision,
  22 Dec 2026: the box's programs play sound but cannot record; no command opens it in v0.71.0, a grant per program
  like the camera's is the planned way). New commands: `osyr box shell`, `osyr box term`,
  `osyr box camera` and `term --camera` (docs/SECURITY.md 11b). An existing box is made again at its first use.
- **The other browser, step B6** (docs/OTHER-BROWSER-PHASE-B.md section 11): the vault fills Firefox's sign-in pages;
  the review's fixes (a private window in front gave the tab behind it, also in v0.70.0; `/look` after a Firefox fill;
  fill outcomes that cannot be known); the assistant asks for the setting through OSYR's own question; `osyr app
  type/key` refuse Firefox's windows; `FIREFOX_NO_SWITCH`; the hint when a page opened in OSYR's own browser instead.
- **Screens by name:** `osyr screen list|off|on|move` (`osyr/screencmd.py`) and the hot-plug retry in the layout
  watcher.
- **Bluetooth:** `bt connect` runs its own discovery, asks a first pairing in a terminal, checks the connection and the
  sound output (`BT_NO_SOUND`); OSYR's own listening skips a Bluetooth microphone (`osyr/micpick.py`).
- **Tab completion** for `osyr` (`osyr/completion.py`, generated `usr/share/osyr/osyr-completion.bash` by
  `scripts/gen-osyr-completion.py`, sourced by the skeleton's `.bashrc`).
- **The vault's import** names entries with no title or address and never stops at one.
- **The Falken browser's copy button** (docs/BROWSER-PLAN.md 15, cog patch 0009): 10 s after the person's gesture,
  the notice "Copied from SITE".
- **Bench:** 14 new kinds in the seven languages (es and en normal, fr ca de it pt measure-only), 98 wordings files:
  `front-this-mail`, `front-this-page`, `front-terminal`, `front-not-referred`, `front-deictic-trap` (held out),
  `away-mail-find`, `away-web-lookup`, `show-the-mail`, `show-the-page` (held out), `browser-other-turn-on`,
  `bt-pair-late`, `bt-pair-notseen`, `screen-off-laptop`, `screen-off-laptop-single`. The benchmark now has 486 kinds
  and 1,722 wordings files (472 and 1,624 at v0.70.0). Not yet measured with a model.
- **Not yet tried on real hardware or in the VM:** all of the above; the checks to run are in `tests/vm-checks.sh`
  (sections `box` and `other-browser-b`) and docs/VOICE-ANYWHERE.md section 14. The design's VM section `[anywhere]`
  (VOICE-ANYWHERE.md 11.2) was not written.

## Sway's yes is not the truth: every screen change is checked (22 Dec 2026, branch `screens-verify`, for v0.72.0)

Found on the owner's 2014 laptop (AMD, `radeon`: no atomic modesetting, wlroots' legacy DRM path; sway 1.12):
`swaymsg output HDMI-A-1 position 1366 0` answered `success: true`, sway's log said `drmModePageFlip failed: Device or
resource busy` / `Backend commit failed`, `get_outputs` kept the old rect. The remembered layout was put back at login
without effect and the watcher then saved the wrong arrangement, so after a restart the two screens were the wrong way
round. What worked by hand: the other screen's power off, a second, the position commands, a second, its power on.

- **`osyr/outputset.py`** (new): `change(commands)` sends output commands, looks at `get_outputs` again (up to 1.5 s),
  compares what was asked (on/off, mode, scale within 1/120, transform, position) and retries what did not take once
  inside that power sequence (power on in a `finally`); DIRECT, RECOVERED or FAILED. Never a loop. v0.71.0's
  `screencmd.bring_on` is now a call of it.
- **Users:** `screenlayout.apply_now` (login, hot-plug, reload) and its never-all-off rule; every `osyr ui display`
  writer (on, off, mode, scale, extend as one batch, mirror's enable; a setting that did not take is not written to
  `50-osyr-displays.conf`); `osyr screen on|off`. FAILED: `SCREEN_NOT_CHANGED` (new, `osyr ui display`),
  `SCREEN_NOT_ON`, `SCREEN_NOT_OFF`; RECOVERED is only logged.
- **The watcher saves nothing wrong:** a marker (`$XDG_RUNTIME_DIR/osyr/screen-busy.json`, pid, at most 60 s) while
  any process of OSYR's changes the screens (`WAIT_OWN_CHANGE`); after a FAILED change what sway shows is kept out of
  the memory while the screens stay so (`KEPT_AFTER_FAILED`; a desktop moved meanwhile is saved with the screens as
  remembered). The transient `power off` is never remembered (a powered-off screen stays `active` in sway).
- **Traces** (docs/TRACES.md): `LAYOUT_CHANGE_*`, `DISPLAY_CHANGE_*`, `OFF_*`, `FALLBACK_ON_*` (`_RETRY`,
  `_RECOVERED`, `_FAILED`), `WAIT_OWN_CHANGE`, `KEPT_AFTER_FAILED`.
- **Tests:** `tests/screenlayout_cases.py` (151), `tests/screen_cmd_cases.py` (81), `tests/display_cases.py` (28), `tests/a11y_cases.py` (61):
  a fake sway that answers success and changes nothing while two screens are lit, one that never changes anything,
  the watcher cases. `tests/doubles/hw.py` knows `power` and a display's `frozen = true`.
- **Bench:** `display-not-changed` (es, en; fr ca de it pt measure-only; `bench/make_display_not_changed_families.py`),
  proven by `bench/solvable.py`. 487 kinds, 1,729 wordings files.
- **After the independent review (same day):** `osyr ui display mode` refuses a mode the screen does not offer before
  anything is sent (sway would answer success with its preferred mode: a false `SCREEN_NOT_CHANGED` on a working
  machine), and a mode is compared with the one sway resolves from the list (closest refresh); the power is read back
  after the sequence (`POWER_STILL_OFF`), never sent to an output a `disable` turned off, SIGTERM gives it back, and
  `screen-dark.json` lets the watcher's start and the never-all-off rule (which now counts lit screens, leaving the
  idle program's blanking alone) power on what a killed sequence left dark; one flock around every change
  (`SCREENS_BUSY` after 15 s), the failed marker removed only by its own process, CLOCK_MONOTONIC deadlines; the
  `SCREEN_NOT_CHANGED` words say nothing was saved and to ask again after replugging; the accessibility zoom's
  scales go through `change()` too (`osyr a11y zoom` says `SCREEN_NOT_CHANGED` truthfully). New codes:
  `SCREENS_BUSY`, `POWER_STILL_OFF`, `DARK_RECOVERED`, `NONE_LIT`, `ZOOM_*`.
- **Version:** MINOR (a new result code and changed behaviour of existing commands).
- **Not tried on real hardware:** all of it. In particular the single-screen variant (a screen's own power cycled
  around a change when no other screen is lit) and whether the 2014 laptop's power sequence also fixes a mode or scale
  change as it fixed the position. Code guide chapters that will need it: `desktop`
  (screenlayout, screencmd, display, the new outputset) and `tests-and-bench` (the new family).

- **Disks and file errors (22 Dec 2026, branch `disk-fix`).** (1) `osyr-automount`: a mount that the kernel refuses for writing (an NTFS volume Windows left dirty by fast startup or hibernation: ntfs3 refuses a read-write mount unless `force` is given, which OSYR never gives) is retried with `ro`; the notice says "read-only" and why; a disk that cannot be opened at all gets the reason in the notice. Both leave a note in `/run/osyr-disks/<partition>` (JSON, root-written, removed on unplugging) that `osyr disk list` reads for the person's own uid: a disk opened read-only is shown `read-only` (with `read_only` and `reason` in `--json`), and a disk that could not be opened is listed as "not opened" (`not_opened` in `--json`) instead of hidden. No kernel option changed: `CONFIG_NTFS3_FS=m` was already on (and `CONFIG_NTFS_FS=m`, only the old read-only name `ntfs`, which is why a hand mount with `-t ntfs` came out `ro`). (2) `osyr passwords export` checks the destination before asking any password and writes through a temporary file (0600) renamed into place; `CANNOT_WRITE` says why. (3) `osyr` turns an `OSError` about a file or folder (read-only disk, no permission, full disk, no such folder) that no command caught into `FILE_ERROR` with the reason, not `INTERNAL_ERROR`. Tests: `tests/disk_cases.py`, `tests/passwords_cases.py`; families `disk-ntfs-readonly` and `disk-ntfs-notopened` (`bench/make_disk_ntfs_families.py`).
- **Review fixes for disks and the vault (22 Dec 2026, branch `review-fix-72`).** `FILE_ERROR` only for the person's own files (a missing program, a missing file under /usr, /etc, /run or ~/.config/osyr and the like stay `INTERNAL_ERROR`); the notes in `/run/osyr-disks` are root:<the person's group> 0640; a failed partition beside one of the same disk that opened is not listed `not opened`. `passwords export` on FAT/exFAT puts the file in place with renameat2 RENAME_NOREPLACE (else an exclusive create), never over a file; removes stale temporary files of killed exports; a temporary name that cannot be removed after a good write is not a failure. The vault's fill takes the window under the vault's only on its workspace and only when that window is really the vault's; a link that is not ours is `LINK_NOT_OURS` with its own notice. The Firefox reminder is truly once (a session flag when its marker cannot be written); `passwords status` checks the switch first and only cheaply whether Firefox is installed. The host's log says `linked` when the link takes it, and an early silent close is `dropped link_closed`, not a refusal (the link now says `{"linked": true}` or `{"refused": why}`). Tests in disk, diag, passwords, otherbrowser, otherbrowser_b, otherbrowser_engine.

## The headset's microphone: one rule for every listening, kept until the person changes it (22 Dec 2026, branch `talk-mic`, for v0.72.0)

Real failure (a laptop with a Bluetooth headset, v0.71.0): conversation mode listened with the laptop's built-in
microphone both times it was turned on (chat.log `talk` `mic`: "Built-in Audio Analog Stereo",
`alsa_input.pci-…analog-stereo`), although the headset had been connected with `osyr bt connect`. That was v0.71.0's
own rule (`micpick.py`: never a headset's microphone by itself, after the hands-free switch failed once on 21 Dec).
The person mutes listening with the headset's own button (it beeps in call mode), so OSYR heard them when they
believed it could not. The owner's decision: conversation mode uses the headset's microphone when it is connected and
keeps that device until the person changes it.

- **`osyr/micpick.py`** is the one place for every listening path (conversation mode, push to talk, dictation, the
  floating prompt, `osyr audio mic check`, meeting recordings): (a) the microphone the person chose
  (`osyr audio mic use`, kept in `voice.json` as `mic`), and only it: not there, listening does not start and says so
  (`MIC_MISSING`); (b) else a connected headset with a microphone; (c) else the default one. Calls and screen
  recordings with `--mic` keep their own (not "listening").
- **Pinned:** every recorder gets `--target <node>` with `node.dont-reconnect` (pw-record, and the echo canceller's
  capture stream), so WirePlumber never moves a stream to the laptop's microphone when the headset goes. A headset is
  recorded from WirePlumber's steady source `bluez_input.<address>` (`bluez5.loopback`), whose use makes WirePlumber
  0.5.14 switch the headset to its hands-free profile while the stream lasts and back to music 2 s after it
  (`autoswitch-bluetooth-profile.lua`; OSYR sets no profile itself).
- **Conversation mode:** says at the start which microphone and why ("listening with X (a headset is connected)",
  and that the headset's sound is of lower quality while it listens and its mute button mutes it); looks every 3 s
  (`pw-cli ls Node`): its microphone gone twice in a row (or the stream ended with it) stops the mode and says so on
  screen and aloud (`lost`, seven languages), never another microphone instead; a headset connected later is offered
  once (`mic-available`), never taken; a new choice by the person (`osyr audio mic use`, also through the assistant)
  moves it once nobody speaks and no answer is under way; the headset's switch to its call mode is traced
  (`bt-profile`) and a headset that never switches is told.
- **Commands:** `osyr audio mic list` (numbered, which one OSYR listens with), `osyr audio mic use
  [headset|computer|auto|<number>|<name>]` (alone: which and why); `osyr audio status` has `listening` (device, why,
  choice, how to change it). `bt connect`'s hint now says OSYR listens with a headset's microphone from the next start.
  Meetings: `MEETING_MIC_MISSING`, and a recording whose microphone went away ends with the reason `mic_lost` and a
  notice (seven languages).
- **Traces** (docs/TRACES.md): tools.log `audio mic` `MIC_HEADSET|MIC_CHOSEN|MIC_DEFAULT|MIC_UNREADABLE|MIC_MISSING|NO_MIC|
  MIC_LOST|MIC_USE_*`; chat.log `talk` `mic-choice`, `mic` (with `why`, `pinned`, a headset's node as
  `bluez_input.<headset>`, never its address or name), `mic` `line: lost`, `mic-available`, `mic-change`,
  `bt-profile`; push to talk's `voice start` `MIC_MISSING`.
- **Review fixes (same branch):** back after a call on the same microphone or stays off with the lost line; a
  missing choice during the mode stops it (`missing`, seven languages); a call's meeting loopback pinned
  (`source_dont_move=true`, pipewire 1.6.6) and every meeting recording looks at its microphone every 3 s; no device
  names in chat.log; `mic mute|unmute|level|check` act on the listening node (by id; the default too when it is
  another, said only in data `also_default`), `audio status` has `listening.muted`; echo canceller, stall and stream
  end check the microphone first; pw-dump unreadable is `MIC_UNREADABLE`/`AUDIO_UNREADABLE` (refused); push to talk
  keeps its decision 30 s (`$XDG_RUNTIME_DIR/osyr/mic-pick.json`, dropped by `mic use`, `bt connect|disconnect|forget`
  and a recorder that died) and notifies once when the microphone differs from last time; rule (b) takes only a real
  headset (`bluez5.loopback`, or a hands-free node of a headset form factor), two headsets by node name; `mic_lost`
  once, and it drops what was heard and not answered; the look runs in its own thread and a change of microphone
  reopens only the recorder and the canceller (the recogniser stays); `mic check` waits up to 4 s for the headset's
  call profile; the osyr tool description gained `| audio mic list|use [headset|computer|auto]`.
- **Tests:** `tests/micpick_cases.py` (115: the rule, parsing, pinning, the commands, the bench's stand-in, the mode
  with a fake microphone: lost, offered, moved, profile); `bt_cases`, `voice_cases`, `miclevel`, `meeting`, `turn`,
  `ptt`, `anywhere_chat` pass. `tests/doubles/hw.py`: a connected `audio-headset` has its `bluez_input.ADDRESS` source.
- **Bench:** `mic-use-headset`, `mic-which`, `mic-headset-mute` (es, en; fr ca de it pt measure-only;
  `bench/make_mic_use_families.py`); not dry-run yet (needs an image with the new command).
- **Model-visible:** new commands and their help; `audio status`'s new `listening` data; `bt connect`'s hint
  (`SOUND_GOES`). The system prompt is unchanged; the osyr tool's description gained `audio mic list|use
  [headset|computer|auto]` (coordinator's approval).
- **Version:** MINOR (new commands, changed behaviour of every listening path).
- **Not tried on real hardware:** all of it (see the checklist in the branch's report).

## A program on the desktop the person names (22 Dec 2026, branch `app-desktop`, for v0.72.0)

A real failure of v0.71.0 (the fine-tuned 4B, a laptop with a monitor: desktops 1 and 4 on the monitor, 2 on the
laptop): "abre el navegador en el escritorio 2". The browser opened on its own desktop (4), as every program does; the
result said nothing about desktops, and the model answered "it is open on desktop 2", twice more after being corrected.
Decided by the owner: the function, by voice too; results that say where the window is; bench families.

- **`osyr/desks.py`** (new): one look at sway (tree, workspaces, outputs): each window's desktop, its screen in
  `osyr screen list`'s words (laptop, monitor, monitor 2) and whether that desktop is on show; `target()` (a number
  1-5, made if it does not exist, as Super+Shift+N does: the keys stop at 5; any existing desktop by number or name;
  `laptop`/`monitor` = the desktop shown there); `move()` sends `[con_id=N] move container to workspace ...` and reads
  the tree again until every window is there (1.5 s): sway's "success" is never taken (the radeon laptop).
- **Commands:** `osyr app move <app|front|chat|browser> <desktop>` (the view stays where it is; the chat's own window
  takes the view with it so the conversation stays in sight), `osyr app run <app> --desktop N` (goes there, opens, checks,
  moves if it opened elsewhere, shows it), `osyr app where [<app>]` (alone: every desktop, its screen and what is on it,
  by OSYR's names, never a title). Codes: `APP_MOVE_FAILED` (with where it still is), `APP_NO_DESKTOP`,
  `APP_DESKTOP_FIXED` (OSYR's browser lives on desktop 2: the hint says `osyr screen move 2 <screen>`), `APP_WINDOW_LATE`,
  `APP_WINDOW_GONE`, `APP_FRONT_NONE`, `APP_OWN_WINDOW`, `APP_NOT_RUNNING`.
- **Results say where:** `osyr app run` adds `desktop`, `screen`, `desktop_shown` (or `window_seen: false`), and its
  `workspace` and text now give the desktop read from sway; the Other browser no longer gets a free desktop chosen twice
  (app run and its launcher: "workspace 3" said, the window on 4). `browser open` (OSYR's browser and Firefox) and a Falken
  view put on the screen add the same three fields, and so does `browser tabs` (the real conversation asked that list six
  times where the browser was). `osyr app list` adds `desktops`/`screens` to running programs (and
  OSYR's browser). The Other browser's launcher logs `placed`.
- **Nothing remembered:** a moved program stays there for the session; next time it opens on a desktop of its own.
- **Model-visible:** one line of the osyr tool's description (decided by the owner): `app run <id> [file] [--desktop
  <n>] | app move <id|front> <desktop> | app where [<id>]: which desktop and screen` (in `tests/browser_sealed_cases.py`
  OTHER_LINES; out of HIDDEN in `tests/toolcmds_cases.py`); the hints of `app run` and `app list` name them.
- **Tests:** `tests/app_desktop_cases.py` (a pretend sway: moves, a sway that says success and moves nothing, refusals,
  chat, front, the browser's fixed desktop, run --desktop, the verified desktop of a plain run, traces without titles,
  the swaymsg double's `desktop.stuck`); `tests/doubles/hw.py` knows screens per desktop (`desktop.outputs`,
  `desktop.shown`) and `desktop.stuck`; `bench/verify.py` "app X on desktop N", "app X not desktop N", "desktop shown N".
  VM checks `app-move-desktop-3`, `app-where`, `app-move-front`, `app-move-no-desktop`, `app-where-all`.
- **Bench:** `bench/make_app_desktop_families.py` (open on a desktop, where is it, a move sway did not do, the person's
  correction with and without a stuck move) and `bench/make_app_desktop_more_families.py` (the rest of the real
  conversation: the person moved it by hand, so the answer acknowledges and stops; "it is not seen on the laptop's
  screen", so one move, never the list over and over, the monitor offered or the screen settings blamed); es, en; fr ca
  de it pt measure-only.
- **The independent review (22 Dec 2026), fixed in the same branch:**
  - one placer for the Other browser: `app run` tells its launcher the desktop (`OSYR_OTHER_BROWSER_DESKTOP`, never
    passed on to Firefox), waits for the launcher to end (up to 25 s: it places the window for up to 20) and then only
    reads where sway has it; `place()` takes a number or a desktop's name.
  - a window that has not appeared is never given a place (no desktop in the text, hint, data or trace: `desktop=unknown
    window=late`), and the hint says not to open it again; with `--desktop` the wait is 15 s and the result is ok with
    `window_seen: false` (`APP_WINDOW_LATE` is gone).
  - only a new window is the one a start opened (its container ids before the start are left out); an old one counts
    only when the launcher merely brought it to the front (the Other browser already open): "was already open", with
    where it is, and `--desktop` moves it.
  - from the chat, `front` is the window frozen when the request began (`OSYR_FRONT_WINDOW`, set by osyr-chat from
    `Session.front`: container id, pid, its start time, app id; never the title), checked with `front.still_there`;
    gone is `APP_FRONT_GONE`. "this window" is that one, or the chat when none was in front; "terminal" is no longer
    the chat.
  - "the browser" means one thing in run, move and where: the one looked at last by sway's focus order (the browser
    tools' rule), OSYR's own when neither was. `app run browser` for OSYR's own shows desktop 2 if it has a window, or
    answers `APP_BUILT_IN` (open it with the browser tool); elsewhere than 2 is `APP_DESKTOP_FIXED`.
  - a failed move says where the windows that did not go are; hidden windows are said as hidden, several desktops all
    said; OSYR's own windows are never a program's; "to desktop number 2" and its words in the seven languages are not
    the program's name; a shown desktop with an odd name is not "screen off"; the browser names screens from sway's
    outputs like `osyr app where`, picks the window looked at last of several, and reads a new tab's place once it is
    on desktop 2.
  - Not a change: other programs may go on desktop 2 (the person asked; the browser's tab logic counts only its own
    engines' windows).
  - Bench: `bench/make_app_desktop_browser_families.py` ("open the browser on desktop 2", OSYR's own or the Other
    browser looked at last; es, en; fr ca de it pt measure-only); the claims checked now include the program's name,
    contractions and "desktop 2 now"; `app run <app> --desktop 2` in turn 2 counts in `corrected` and `not-seen`;
    `verify.py` "window X on desktop N" (the swaymsg double's `desktop.windows`, and `swaymsg bench-window` for the
    Other browser's stand-in, which now ends like the real launcher). VM check `app-move-chat-stays`.
- **Not tried:** on real hardware, in the VM, with a model.

## v0.72.0 (22 Dec 2026): programs on the desktop you name, saved prompt head, the headset's microphone, disks and file errors

MINOR (new commands and visible behaviour; `docs/VERSIONING.md`). What it brings, each piece described in its own
section above (branches `screens-verify`, `talk-mic`, `app-desktop`, `disk-fix`, `fx-fill`, `speed-4b`, `pair-fix`,
`box-mic`, `weekly-build`, `train-fixed`):

- `osyr app run --desktop`, `app move`, `app where`; results say the window's real desktop and screen.
- The local model's saved prompt head and prefix restored when an application opens or a conversation starts
  (`head-u<uid>-<hash>.bin`; llama.cpp patch for context checkpoints; carried over by `osyr update image`).
- One rule for the microphone of every listening (`osyr audio mic list|use`); a lost microphone stops the mode and says so.
- NTFS left dirty opens read-only; `osyr disk list` shows it; `osyr passwords export` checks the place (`CANNOT_WRITE`);
  `FILE_ERROR`; the vault fills the other browser with the vault locked; `LINK_NOT_OURS`; one reminder of the switch.
- `osyr ai pair|add`: address checked (`AI_BAD_URL`), key headers and `/v1` tried, advice per failure.
- The box: `osyr box microphone allow|forget`, `osyr box term --microphone` (its own sound server, per program).
- Every screen change verified (`SCREENS_BUSY`); bench: fixed-form proof, training-round plan
  (`docs/TRAINING-ROUND-FIXED.md`), new families. The weekly build (`docs/WEEKLY-BUILD.md`) is scripts, not in the image.
- Fixes: three stale cases of v0.71.0's tests (update, laptopfix, memorder); the front tool's description.
- Not tried on real hardware: placement with a second monitor, a lost headset, a real dirty NTFS disk, the box's microphone.

## The read-ahead in stages, planned from the replies' speed (22 Dec 2026, branch `warm-fix`, for v0.73.0)

Seen in a report of the i5-1035G1 laptop (4 cores, thermally limited), v0.71.0: the read-ahead of the fixed prompt
failed at every start, six times in a day. It planned 216-233 s from 27.8 tokens/s (`osyr ai advise`, measured once on
the cool machine after the installation) while the replies read at 8.5-18.8 (median ~15): the 6,156 tokens needed
~430 s, hit the 300 s limit, nothing was saved, every start asked for a file never written (`restore=HTTP 400`:
llama-server's answer to a restore of a missing file, which also empties the slot) and the first answers read the
whole prompt cold (354 s). Changed (`osyr/warmup.py` header, `osyr-chat` `warm_prefix`):

- The speed planned with is the slower of the measured one and the replies' own (`warmup.record_read`: replies only,
  reads of 300 tokens or more, not right after a resume, the low quartile of the last 8 once there are 3, kept per
  model and per setup, so mains and battery do not wipe each other; `ai-read-speed.json` beside `ai-speed.json`).
- Stages: the head (~2,450 tokens) is read and saved before the rest; a start that stops in between keeps it and the
  next one reads on from it. Each stage is read in pieces of 1,024 tokens (512 first while the speed is unknown), so
  the read-ahead gives up between two pieces; a piece given up on its timeout still runs on the server to the end of
  its 512-token batch (about a minute at 8.5 tokens/s), traced as `stopped`. The real speed of the pieces corrects
  the plan; a piece that llama-server read from its start again (`reread`: another program on slot 0) ends the read,
  and only one read-ahead per account runs at a time (a lock in `XDG_RUNTIME_DIR`).
- The limit is 900 s per start (was 300: the i5 could never finish its rest after the head, so its first answers
  would always read ~3,700 tokens cold);
  a stage the speed says cannot finish in what is left is not begun. The A8 (1.4 tokens/s) still never begins.
- Only states this account saw saved are asked for (`warm-saved.json`); a restore counts only with its stage's token
  count (`n_restored`), also before a request (`prefix_restore`). `osyr update image` carries the head alone too.
- Where nothing can be saved (more than one person, or a save refused this boot: `warm-notes.json`) the limit is
  the old 300 s. A read-ahead not wanted any more (the person chose another provider, or a new one started) stops
  before its next piece, and no request waits for it (`Session.start_warm`, `Chat.cancel_warm`). After an update from
  v0.72.0 (prefix carried, no head) the head is read again only while no question waits, and only once per boot if
  its save fails.
- A question sent meanwhile used to wait for the whole read (the same prompt: no slower, but also when its tools
  differed). Now the read finishes only the stage the question reads anyway (same tools and system message: everything; an application
  opened by its words: the head) and stops after the piece it is reading otherwise (`Agent.warm_waiting`).
- Not done: no rule skips the read when the CPU is hot or on battery (none exists; the trace now carries the
  temperature and frequency at its start and end, to decide with evidence). Tests: `tests/warmup_cases.py` (stand-in
  server with a reading speed, a stalled piece, 400s, wrong counts, questions arriving, cancel, refused saves, a
  slot that keeps reading from the start).
- Not changed after the review: old saved states are still pruned only when the model starts (osyr-llama keeps the 3
  newest per kind and account; the chat cannot reach the service's folder, and giving the guard file access was not
  worth it), and `osyr update image` carries the newest head whatever prompt it was saved for (its name cannot tell;
  one that does not match is never restored and is pruned at the next model start).

## The processor's power limit (22 Dec 2026, branch `power-limit`, for v0.73.0)

The owner's 2019 laptop: the firmware keeps the long-term limit at 19 W (msr) and 15 W (mmio) though Intel allows 25 W; set by hand it is lost at a restart, and measured it gave the same model speed and about 10 degrees more. Now an administrator chooses it: `osyr sys power limit [<watts>|default]` (show, set, restore), kept in `/etc/osyr/power-limit.conf` (root; written only by `osyr-settings-root power-limit`, wheel only) and applied by `osyr-power-limit.service` at start, on resume and on a power-source change (udev), only while plugged in; the values read just before OSYR's raise, and the ones it wrote, are kept per domain in `/run/osyr/power-limit-state.json` (nothing is written unless OSYR raised; on battery or after `default` the old value is written back only where the domain still holds what OSYR wrote; the udev guard `osyr-power-limit-event` starts the unit only when a charger or battery status changed). Only the long-term constraint of the package domains, both interfaces; bounds: 5 W up to twice the highest of the firmware's long-term value and `constraint_0_max_power_uw`, never above 65 W (38 W on the 2019 laptop). No powercap: `POWER_LIMIT_UNSUPPORTED`, exit 0. The assistant may change it after the person's yes (the usual question), administrators only through the helper (`ADMIN_ONLY` otherwise). `tests/powerlimit_cases.py`; bench `power-limit-set-LANG`, `power-limit-ask-LANG`. Not tried: the real laptop, resume from sleep, the udev event (VM checks `power-limit-*`).

## Sound fixes from a real laptop (branch `sound-fix`, for v0.73.0, 22 Dec 2026)

HP laptop, Realtek ALC236, built-in microphone: five failures from its report.
- Hot microphone: the watch lowered only for clipping of the person's own frames; the card's level was back at its maximum
  at every boot (WirePlumber kept nothing, see 5) and the room floor (-48 dB) was never looked at. Now `miclevel.Watch.rejected()`
  (two utterances in a row let go as noise with a hot floor or clipping: one step down) and `start_check()` (3 s into a
  session, capture at its maximum and floor over -50 dB: two measured steps at most, at 3 s and, if the first took one, 1.5 s later with the floor measured again); the manual level is never touched. The assistant's
  own greeting no longer counts as clipping (it caused the false "too loud" warning).
- Silent failure: 3 utterances let go in a row (or 2 over 20 s): "I cannot hear you well: I am listening with <microphone>"
  and how to change it, once per conversation, 7 languages.
- "Mhm" is no request unless the assistant asked a question (`talk.backchannel`, `Talk.asked`).
- The natural-voice verdict is tied to its conditions (provider, CPU busy), limits 2.0 s / 0.7 rtf, measured again when the
  provider changes; the fast-voice notice names "use the natural voice".
- WirePlumber's state folder is made and WirePlumber restarted once after the home opens (`userunits.wireplumber_state`).
Tests: `miclevel_cases.py`, `voice_cases.py`, `userunits_cases.py`; VM: `tests/vm-checks.sh` [sound].

## Keyboard swap and restart of the local model (v0.73.0, branch `sys-fix-b`, 22 Dec 2026)

- `osyr sys keyboard` lists the keyboards by short name; `osyr sys keyboard swap-alt-win on|off [keyboard]` writes
  `input "<identifier>" xkb_options altwin:swap_alt_win` to `~/.config/sway/config.d/11-osyr-keyboard-swap.conf`
  (the person's own folder; sway applies it at login and when that keyboard is plugged in) and to the running sway.
  No root path; the identifier is checked before it is written. The listing runs without a question in the chat, the
  change asks. Code: `osyr/keyswap.py`; tests: `tests/keyswap_cases.py`; help.md under the shortcuts table.
- `/gpu`: measuring right after a restart met 502/503 or a refused connection and ended GPU_FAILED (EXIT_1); now
  `models.measure_when_ready` waits for /health and asks again, `gpu off` and the way back to the processor wait for a
  model that was running (never load one that was stopped), and the chat waits for the model after `/gpu on|off`.
  An empty reply or 502/503 from the local model during a restart waits once per turn and asks again, said in the
  person's language (`core.Agent.wait_restart`; tests: `tests/gpurestart_cases.py`). No bench family: the model does
  not act differently, the chat handles it.

## A real laptop's sleep, connections and the local model (22 Dec 2026, branch `sys-fix`, for v0.73.0)

From the owner's HP 15s (RTL8822CE wifi + USB Bluetooth 0bda:b00c) after a suspend and resume.

- **Bluetooth vanishes after resume.** `usr/lib/osyr/osyr-bt-recover` (root, fixed words only) and the sleep hook
  `osyr-bt-sleep`: before sleep it records the adapter and its USB port (`/run/osyr/bt-seen`, `/var/lib/osyr/bt-adapter`);
  where the adapter is known to vanish (id list, or lost once here: `/var/lib/osyr/bt-lost`) it unloads `btusb` first.
  After resume `osyr-bt-recover.service` (started with `--no-block`) loads it again and, if the adapter is missing, tries
  reload `btusb`, re-authorize the device, power-cycle its USB port, logging each step (journal tag `osyr-bt-recover`);
  never the xhci controller or a hub. `osyr bt reset` does it by hand (`osyr-settings-root bt-reset`, a person's no-password
  rule, `secchecks.PEOPLE_RULES`). `bt.py`: with an adapter seen earlier in this boot or recorded for this computer the
  answer is `BT_ADAPTER_LOST` ("The Bluetooth adapter has disappeared (it happens after sleep on some computers). Run: osyr bt reset. If that does not bring it back, restart the computer."), not "This computer has no Bluetooth".
  Tests: `tests/btrecover_cases.py` (29), `bt_cases` (63), `settings_cases` (249), `secstatus_cases`. Not tested on hardware.
- **The first request after a resume waited 120 s.** Every request opens a connection of its own (urllib keeps none),
  so nothing was pooled; the dead part was a connection started while the network settled. `warmup.first_byte_limit`:
  for a remote provider that is not a llama.cpp server, within 15 min of a resume (the `/run/osyr/resumed` stamp) and
  before an answer has come since it, the wait for the first byte is 25 s (`resume_first_byte` in chat.log); the chat's
  existing single retry per turn (nothing at all came back, no tool run: `silent_retry`) then opens a fresh connection.
  `tests/agent_cases.py` (+6).
- **The local model loaded though an outside provider is chosen.** `ai.public()` (`osyr ai list`) asked the local model
  its name (a request that loads it); it now asks only when the local model is the active provider or `local_up()` (a
  poll of /health that never loads) says it is loaded. `sys.t_model()` (the selftest, run by `osyr-diag`) loaded it too;
  with an outside provider chosen it only looks. Checked and left as they are: the status bar (lets go when remote),
  `power.llama_busy` (a 502 means "next start", no restart), `look.can_look` (local only), the chat's fallback to the
  local model when the outside provider cannot be reached. `tests/localwake_cases.py` (7).

## 22 Dec 2026 (v0.73.0 prep, branch sys-fix-a): quiet timers and a bounded sway.log

Found on the owner's HP laptop (an afternoon of logs): 417 of 625 `tools.log` lines were `remind agenda` ("0 told"), each a
systemd unit and a Python start every minute, and `sway.log` had grown to 3.7 MB from one wlroots error ("Atomic commit
failed" / "Page-flip failed", 18,567 pairs after one resume).

- **Agenda reminders (`osyr/remind.py`).** No more 1-minute timer. `arm()` sets the user timer
  `osyr-agenda-notices-<stamp>` (a new unit each time, so a run that arms its successor never clashes) for `next_wake()`:
  the first reminder of the next 2 days, or News' next due time (`news_app.next_due()`: its daily time, the retry after a
  failed try, 45 minutes after the last alert check), never more than 12 h ahead and never before the next minute. It runs
  at login (`remind restore`) and at the end of every `remind agenda`. A path unit `osyr-agenda-watch` runs
  `osyr remind arm` (hidden) when `~/Calendar/agenda.ics` or News' settings change. After sleep the timer fires at once if
  its time passed (realtime timers do), so no resume hook is needed; a time-zone or clock change is covered by the 12 h cap.
  A run that told nothing leaves no line in tools.log (`Result.quiet`, honoured by cli.py); a failed arming is
  `ARM_FAILED` and is logged. Tests: `agenda_cases.py` (129), `news_cases.py` (56), `remind_cases.py`; vm-checks
  `agenda-timer-armed`, `agenda-watch-path`.
- **Home-key sweep: left as it is.** `osyr-homekey-sweep.timer` (every minute) is the safety net for a session that ends
  without PAM's close (docs/MULTIUSER-PLAN.md 2.3.2); it runs as root and writes nothing to tools.log (only the journal's
  start/finish lines). Event-driven (logind's SessionRemoved on D-Bus) would need a resident daemon to replace one
  short-lived process a minute, and a missed event leaves a home unlocked: not changed, no security behaviour touched.
- **sway.log (`osyr/logcap.py`, `usr/lib/osyr/osyr-logcap`, `osyr-session`).** sway runs under `osyr-logcap`: a line
  repeated more than 5 times (compared without its time stamp, with numbers and addresses blanked) is only counted
  (a note at 10, 100, 1000... and at the end), the file stops at 1 MiB and the last 200 lines go on in `sway.log.tail`
  (collected by `osyr-diag`). The first occurrences stay. Exit code is sway's; if osyr-logcap cannot run (125) sway writes
  the file itself as before. Test: `logcap_cases.py` (21).

## Review fixes of the Bluetooth recovery (22 Dec 2026, branch `sys-fix-d`, for v0.73.0)

- The recovery acts only on the recorded device: the USB id on the port must match (and never a hub, class 09) before
  `authorized` or the port's `disable` is written; otherwise only the `btusb` reload runs and the log says why.
- Lost vs unplugged: records carry `removable|fixed|unknown` and a lostable flag (fixed, non-USB, listed id, or lost once);
  a removable dongle gone is `BT_UNPLUGGED` (shown as no adapter), never "disappeared". Records expire after 5 boots with no
  adapter, or when the port holds another device or the id changed (`note`, now `osyr-bt-note.service`, a oneshot of its own:
  the `ExecStartPost` ran inside bluez's read-only sandbox and never recorded). All adapters are recorded; a non-USB one
  says only a restart helps. `flock` between `reset` and `post` (`BT_BUSY`). The pre hook's `modprobe -r` has a 5 s limit;
  `osyr bt reset` waits 150 s for root's 120; `ReadWritePaths` narrowed to `/sys/devices`, `/run/osyr` a kept `RuntimeDirectory`.
- Tests: `tests/btrecover_cases.py` (52), `bt_cases`, `settings_cases`.

## Review fixes: sway.log cap and the agenda timer (22 Dec 2026, branch `sys-fix-e`, for v0.73.0)

- `logcap`: exit 125 only when the log cannot be opened before the program starts; after it starts, any write error
  (disk full) only stops the log, the pipe is still drained and sway's own code is returned (so `osyr-session` never starts a
  second sway). logcap makes `.sway.logcap-ready` once sway runs; `osyr-session` falls back to the direct redirect only when it is
  missing (logcap could not run, 126/127, a traceback). Repeat table keyed on the first 256 bytes; tail lines cut at 2000 bytes.
- Agenda timer: armed in a `finally`; an hourly transient `osyr-agenda-fallback.timer` runs `osyr remind arm`; the time is given in
  UTC; `osyr sys time zone` re-arms; a taken unit name counts as armed when that timer is active (else a suffixed name is tried);
  the watch is made again when the files to watch change (News installed later, `agenda-watch.json`).

## Review fixes of sys-fix: keyboard, first-byte limit, restart wait (22 Dec 2026, branch `sys-fix-f`, for v0.73.0)

- **HIGH 3, not real for sway 1.12 (read in its source):** an `input "<id>" ...` line stored before the device exists
  is merged with the `input type:keyboard` block when the keyboard appears (`input-manager.c apply_input_type_config`:
  type first, the line on top); a later `swaymsg input type:keyboard xkb_layout ..` is merged into it
  (`merge_type_on_existing`, the line has its `input_type` by then), and a keyboard not plugged in at that moment gets
  the newest type block at its next plug. So the one line is enough and the layout and repeat are kept; no full block,
  no extra exec. What was real and fixed: identifiers with `( ) ,` were refused; they are now written inside the quotes
  (a quote, backslash, `;`, space or line break still refuse). Not testable without sway: check on the laptop that the
  Microsoft keyboard keeps the Spanish layout and repeat after login and after a replug.
- **HIGH 4, real, fixed:** the 25 s limit applied from the headers to the first word too (the claude path left it on the
  socket; the llama.cpp-style path used it for every read before the first content). Now `sess.silent_s` (25 s) is only
  the connect+headers limit; `sess.silent_after_headers` (the usual one) applies as soon as the headers are in.
- **MED 11, real, fixed:** Ctrl+C while `wait_restart` waits now ends the turn like any Ctrl+C (`interrupted()`, the
  question taken back). **LOW:** the guard's "too many requests" 503 is no restart (no wait). `ai.public()`'s
  `local_up()` poll: already true, the guard never wakes nor holds the model for a poll of /health (guard `route`, `wake: not poll`),
  so nothing changed. `sys.t_model` with an outside provider says WARN "not checked: ..." (was OK). The `bt-lost-*`
  bench checks are stricter: the restart answer must name the computer (no more "turn it off and on"), a failed reset may
  not claim success (`CLAIMS_BACK`, new wrong4), a worked reset needs a success claim and no restart advice.

## Guards against hopping and repeated reads, smaller lists for the model (22 Dec 2026, branch `chat-guards`, for v0.73.0)

From the report of the owner's 2019 PC (v0.71.0, local 4B): one request went use_browser, use_slides, use_notes,
use_photos, use_mail (five whole-prompt reads under "named", 52 minutes) and another use_mail, use_notes (17 minutes)
for a calendar question; told "I do not see it", the model called browser_tabs five times with the same result.

- Hopping (`Agent.hop_refusal`, core.py `MAX_APP_OPENS`): under "named" and "choose", while an application opened for
  this message (by the person's words, the chooser or use_) has had no tool called, a use_ of another one is not
  opened: the result (`APP_NOT_OPENED`) names the open one (the one the person's words point to first, never just the
  last opened), its read-only tools first, and says "if X is what it needs, call one of its tools; if you need Y
  instead, call use_Y again; or answer the user"; the tool list does not change. It opens when the message names it,
  when the request's words point to it (`likely_apps`: every LIKELY_APP match, now with mind maps and "el tiempo"),
  when the model asks for the same one again (the refusal's repeat is then taken back), or after a tool of the open
  one ran. Under "fixed" an opening reads nothing again, so only the cap applies there. At most 3 opened by the model
  per message. A refusal counts as a repeat; two end the turn with their own line and trace (`stopped` why `hops`) and,
  without a last word from the model, `HOPS_SAID` (7 languages: "I wasn't sure which application to use..."). The
  handover to a second model starts this afresh. Replaces `hop_guard`. The agenda's use_ tool now says "(calendar)"
  (+11 characters, ~3 tokens, of the fixed prompt); LIKELY_APP knows calendrier/calendari/Kalender and the browser's
  names.
- Repeats across turns (`Agent.same_as_before`): an application's quiet call (`Applications.is_quiet`: readOnlyHint
  and idempotentHint, not open world, no view; `browser_tabs`, read-only but not idempotent, only with no argument,
  its listing form) made again with the same arguments gets "Same as before (code)..." instead of the result when the
  result is the same, nothing that may change anything ran in between (`changes_state`; osyr-chat knows its own
  reads, `QUIET_OSYR`), the same provider read it and the earlier result is still whole in the conversation. It does
  not count toward the turn's repeats ("again, please" for two unchanged lists is fair). The call still runs: a
  change made by hand shows. Traced as `tool` `REPEATED` with `earlier`.
- `osyr app run Other browser` (two words, unquoted): the words together are the application when they name one
  (`app.name_in_words`); otherwise APP_NO_SUCH_FILE's hint says to use the id or quote the name.
- `app list` and `bt` device lists in fewer words for the model only (`for_model` in osyr-chat): no built-in
  descriptions or `where: system`, no Bluetooth service ids (`bonded` kept when false); a sample list went from ~5,300 to ~1,500 characters, a
  14-device scan from ~4,800 to ~1,800. The command's own output is unchanged.
- Provider switch: nothing to build. The form already follows the provider at the switch (`set_app_form`, since
  v0.50.0); the report's 2,086 tokens after `ai use vps` were the Notes listing under "fixed" read once at the end
  (12,099 cached), not a re-read.
- Tests: agent_cases (hop and same as before, through real turns), turn_cases (for_model, changes_state),
  app_desktop_cases (two words). Bench solutions that hopped (chat-recall-es, contacts-merge-twice-es, docs-format-es,
  call-group-link-es) lost their useless use_ calls; two that open a second application nobody named
  (agenda-then-mail-move-en, slides-chart-new-es) ask for it twice; each says so in its `edited` field. Bench
  (bench/make_app_hop_families.py): app-hop-browser, app-hop-calendar and app-repeat-tabs, es and en, measure-only
  fr, ca, de, it, pt; wrong solutions hop or repeat browser_tabs; verify.py's new `use_calls <= N` fails a hop.
  The desktop-2 wordings left app-hop-browser (app-desktop-browser checks the desktop).

## small-73 item 1 (23 Dec 2026, for v0.73.0): the camera and the microphone together in the box

The two grants were already independent (camera.json and microphone.json, own commands, own logs, kept across box restarts; one command never touched the other), but `osyr box term --camera --microphone` was refused (USAGE "One at a time"), so a program could not have both. Now `camera_session(with_mic=True)` starts one container with the camera node and the microphone's own sound server; the program needs both grants and both locks free. Tests: `camera_and_microphone_cases` (box_cases).

## small-73 item 2 (23 Dec 2026, for v0.73.0): USB "safe to remove"

`osyr disk eject` already said "<name> can be unplugged now." on success. New: when the disk is busy it says "Do not unplug <name> yet: it is still in use by <programs>" (names of the person's own programs, read from /proc, never arguments) and the command to run again; other failures say "Do not unplug". `osyr disk list` with no disk adds that a phone on a cable is not a disk (MTP is not supported) when /sys shows an imaging-class or MTP interface. Tests: `unplug_cases` (disk_cases).

## small-73 item 3 (23 Dec 2026, for v0.73.0): NO_ENTRY_FOR_SITE names near sites

The vault's answer carries `near` (site names of entries with the same registered domain: www., a subdomain, http, another port; never users or secrets) and `near_count`. The person's notice and a typed `osyr passwords fill` in a terminal show the names; the assistant (browser autofill, `osyr passwords fill` without a terminal) gets only the count and "see osyr passwords list", because site names reach it only through `list` (which asks first after outside content). Tests in passwords_cases (vault_cases, fill_cases).

## small-73 item 4 (23 Dec 2026, for v0.73.0): shellguard test made deterministic

`pkill -kill -f 'osy[r]'` was refused only because some ancestor of the test (tmux, a wrapper shell) had `osyr` in its command line; run from a process tree without one (a detached run) it answered confirm. The suite now starts a stand-in chat (`exec -a osyr-chat-standin sleep`), waits until pgrep lists it, and gives its pid to the guard as the chat's. No guard change.

## small-73 item 5 (23 Dec 2026, for v0.73.0): the voice engine is easy to find

`osyr audio voice` (bare) now always has an Engine line (natural or fast, why, how long the natural voice took and when, the one command to change); the chat's command list explains the engine words. Tests: `engine_line_cases` (voice_cases); browser_sealed_cases lists the one added phrase.

## small-73 item 3, review fixes (23 Dec 2026, for v0.73.0)

Near sites: only the same host (with or without www., another scheme or port) is named; other hosts of the same registered domain are only counted (no public-suffix list on the image, so victim.github.io and evil.github.io cannot be told apart). The notice no longer advises adding the password for the page in front: it says the page has a different address and to add it only if sure it is the same service. The vault names sites only to a caller that sends `names: true` (the person's key or own terminal, never when OSYR_CHAT_SESSION is set); names are cleaned to address characters and capped at 80. holders() in disk.py lists only the caller's own processes.

## Links in a terminal without the mouse (v0.74.0, branches `url-copy` and `next-74`, 23-24 Dec 2026)

From a real use: the sign-in link a command printed inside the box could not be copied (OSC 52 is off by design, the
program had the mouse, the link was wrapped). Done:

- `foot.ini`: `show-urls-copy=Control+Shift+y`; `[url] launch=/usr/lib/osyr/osyr-term-open-link ${url}`.
- foot patches (`board/osyr/patches/foot`, hook in `external.mk`): 0001 the jump labels always carry the address the
  link really goes to; 0002 a label that the window's edge would cut moves left.
- `/usr/lib/osyr/osyr-term-open-link`: only http(s), then a prompt with the site and the whole address before
  `osyr browser open --new-tab` (from the code review of 24 Dec: a `file:` link became a web search, a refused link
  was silent, and a label could be cut or covered).
- help.md ("Copy and paste"), docs/SECURITY.md ("The terminal"), cases in `tests/box_cases.py` and `theme_cases.py`.

Not done: the keys pressed on a real terminal (the tests read the files and run the opener with stand-ins).

## Windows, keys and pasting (v0.75.0, branches `desk-keys`, `session-restore`, `edit-keys`, `fx-quit`, `night-74`, 25 Dec 2026)

**Alt+Tab and screenshots** (`desk-keys`)

- Alt+Tab, Alt+Shift+Tab: every window of the session, most recently used first, in a list; letting go of Alt goes
  there, Escape stays. `osyr/switcher.py`, started by sway (`/usr/lib/osyr/osyr-switcher`); the keys are `nop`
  bindings it hears through sway's `binding` event. sway 1.12 cannot run a `--release` binding on Alt after Tab was
  pressed, so the list is a layer surface with the keyboard (a small Wayland client in Python, no new package), which
  is told when Alt is let go. Without the list it switches at each press and settles after 1.2 s. The scratchpad (the
  browser's other tabs) is not listed; nothing on the locked screen.
- Print Screen saves and copies (`osyr-screenshot --clipboard`); Shift+Print Screen and Super+Shift+S a rectangle
  (`--area`; also `osyr ui screenshot --area`). The assistant's own screenshot does not touch the clipboard.
- Cases: `tests/switcher_cases.py`, `tests/screenshot_cases.py`; checks in `tests/vm-checks.sh` (not run yet).

**The windows of the last session** (`session-restore`): `osyr ui restore` and its watcher (`osyr/restore.py`;
ARCHITECTURE "The windows of the last session", SECURITY; the table row above), after an independent review: windows
that could not be opened are kept apart, a crash is not a log-out, the person's desktop and views are left alone.

**The same editing keys everywhere** (`edit-keys`). The owner's request: only Ctrl+C, Ctrl+V, Ctrl+Z and Ctrl+Y, in all
places; and copying from Claude Code with the mouse.

- foot: `clipboard-copy-selected=Control+c` (patch 0003), `clipboard-paste=Control+v`, `[mouse] drag-selects=yes`
  (patch 0004); Ctrl+Shift+C and Ctrl+Shift+V do nothing (`noop`). OSC 52 stays off.
- Shell: `/usr/share/osyr/edit-keys.bash` (from `~/.bashrc`, and in the box's shell from `osyr/box.py`): undo, redo, the
  suspend key off only at the prompt, bracketed paste on. Every interactive bash reads it, also root's and a person's
  with a `~/.bashrc` of their own: `/etc/bash.bashrc` (bash patch 0001 turns that file on) and
  `/etc/profile.d/osyr-keys.sh` for login shells. Readline's own default is on too (defconfig, `/etc/inputrc`).
- Chat: `osyr/editkeys.py` (readline's undo, a redo of ours), the typing during a turn (`chatline.py`), the floating
  prompt (`osyr-ask`, which now takes a paste as one line).
- wmenu patch 0002: Ctrl+V (it was Ctrl+Shift+Y, once), Ctrl+C, Ctrl+X, Ctrl+Z, Ctrl+Y; Esc closes, Ctrl+C no longer.
- Already right: the browser's pages (WPE WebKit), Firefox, LibreOffice.
- Tests: `tests/editkeys_cases.py`. An image built before this needs
  `make foot-dirclean wmenu-dirclean readline-dirclean bash-dirclean`. Nothing in the image links readline statically
  (bash, Python, sqlite, gnupg, nftables, util-linux's fdisk, iwd, bluez and pipewire's pw-cli use the shared library),
  so nothing else is rebuilt for it; but with per-package directories those packages keep a copy of the old library,
  and one of the copies would win in the image: once readline is built again, `scripts/per-package-stale.py --fix`,
  then `make` (post-build stops the build when old copies remain).
- After the review (25 Dec 2026): a paste during a turn sends nothing; what was typed or pasted before a [y/N] never
  answers it (chat, `osyr` commands, `osyr-install`, `osyr-diag`); held keys copy or paste once; a held mouse press is
  dropped when the window changes size; the suspend key comes back in the shell left with Ctrl+D.
- The prompts that were left (25 Dec 2026, branch `prompts-76`): the same rule in `osyr-firstboot`, `osyr-hwtest`
  (`yesno.typed`, which now takes the answer to give when keys do not stop: a no also for a [Y/n]), `osyr-console` and
  the call window (`editkeys.fresh`). Cases in `tests/editkeys_cases.py`; not tried on a real desktop or a built image.
- Review of that (25 Dec 2026): the call window binds an answer to the question and list shown and never loses hang up
  or mute (`editkeys.fresh(taken=)`); `read_password` drops what was typed before it; `fresh`'s quiet time is 150 ms
  (a 30/s held key showed gaps over 70 ms and ended the old 50 ms); the start-up window marks pastes at its question and
  drops what waited before the shell; the disclaimer is never passed by keys that do not stop.

**The end of a session and the other browser** (`fx-quit`): Firefox ESR does not write its windows down on SIGTERM,
so `other_browser.quit_in_order` asks each window to close (at most 15 s; SIGTERM and the save of before the closing put
back if a window stays), at a log-out (`logout.py`) and at a power-off or restart
(`osyr-other-browser-quit@.service`, ordered by `osyr-session-end.target`); the windows it restores are gathered on one
desktop. `osyr-homekey close` and `sweep` send SIGTERM and give up to 5 s before SIGKILL (docs/MULTIUSER-PLAN.md).

**Small fixes** (`night-74`): "les nouvelles" names News under the fixed tool form too; the browser creates every folder
on the way to its profile and icon store 0700. Bench and tests: a `--system` bench session turns off the control-group
rule for administrator lines, security-status proofs, night-test cases that depended on the machine.

**The encrypted home locks at the log-out** (`homekey-manager`): seen on the v0.74.0 image in QEMU, the key of a
person's home was only taken away by the next minute's sweep, 50 to 58 s after the log-out (`live_sessions` counted
the user manager's own logind session, the session being closed still read "active", and `close`'s terminate-user
ended the helper itself). `homekey.py`: manager classes do not count, the session the PAM program leads is the one
being closed, `close` does not ask logind. At most 4 s in the same test. `[home-locks-at-logout]` in
`tests/vm-checks.sh` (run with the branch's files put into the VM, not on a built image).

**Python's prompts mark pastes** (found by the review of `prompts-76` before the release was signed): CPython's
readline module turns `enable-bracketed-paste` off each time it reads the init file, so the line of
`/etc/osyr/inputrc` did nothing for `input()`: a paste at the chat's prompt or at a question still ended at its own
line break. `editkeys.mark_pastes` turns it on after the import and before each question and prompt (`yesno.typed`,
`osyr-chat`'s `typed_answer` and `typed_line`; not with TERM dumb). `tests/editkeys_cases.py` now looks for the
terminal being asked (before, the cases sent the marks themselves and proved nothing about it).

Not done: foot, wmenu and bash built with the patches; the keys, the mouse, the list, slurp, the clipboard, the restore
and the browser's closing on a real desktop; the new checks of `tests/vm-checks.sh` have not been run.

## Firefox as the browser and questions (v0.76.0, branches `fx-main-a`, `fx-person-open`, `prompts-76`, 25 Dec 2026)

## Firefox as the browser, phase A step 1 (25 Dec 2026, branch `fx-main-a`)

Decided by the owner on 25 Dec 2026: cog will be removed and Firefox becomes the browser. This step is the routing
only; cog stays, and with Firefox not installed everything is as before.

**The one decision** is `other_browser.the_browser()`: "firefox" when a version is in place (its `current` link; the
launcher checks every file and refuses a copy it cannot trust), "cog" otherwise. `browser_app.py` and `app.py` ask it.

- "Open the browser" (`browser.open` with no address or a browser's name, `osyr app run browser`) shows Firefox,
  starting it if need be.
- The person's addresses (Super+O, Super+T, a terminal's link, `osyr browser open`, a view's button) go to the
  launcher (`--open`): it starts Firefox with the address, or gives it to the running copy as a new tab through the
  extension.
- The assistant's addresses go to Firefox (started if need be, its host waited for) only with `browser.engine.firefox`
  on. With it off they stay in cog: the page's text for the assistant is cog's, and the launcher still takes no address
  from the assistant.
- Links of other programs: `osyr-link.desktop` and `/etc/xdg/mimeapps.list` (`--link`; nothing when Firefox is not
  installed). There is no `xdg-open` in the image; only programs that use GIO's default handler follow this.
- Firefox opens on workspace 2; on a free one from 3 while a Falken browser window is on 2.
- What is typed in a window of the Falken browser or its tab bar stays there (`OSYR_BROWSER_KEEP=cog`).

**Known gap (closed later: "An address opens in the running Firefox", below).** With `browser.engine.firefox` off
(the default) no host is accepted, and Firefox is started with
`--no-remote`: a running copy cannot be given an address. It is brought to the front, the address is put on the
notice asks the person to type the address there (the clipboard is never touched: any program's link would replace
what they copied). A tabs-only channel comes later.

**After the review** (same day):
- A copy the launcher refuses (unsafe, foreign files, half installed, ended at once): said once, and the person's
  open or link goes to cog.
- The assistant's open with a running copy and no host waits 4 s, then does what it did before.
- One launcher at a time looks for a running copy and starts one (a lock in the runtime folder).
- The quiet mode (`FALKEN_STAY=1`) starts Firefox if need be and moves neither the screen nor the focus (the new
  window takes a moment on the screen until it is moved).
- `browser` means Firefox, once installed, in `app run`, `app move` and `app where` alike (cog: "falken browser").
- `osyr-hwtest`'s web test reads pages, so it stays in cog.
- The launcher still refuses `https://a.example?m=x@y.z` (an "@" before the first "/") and `http://my_nas/` (an
  underscore in the name), which cog opens.
- The launcher takes no address where `OSYR_CHAT_SESSION` is set, so a person's click inside a program the assistant
  opened (it inherits the variable) is refused too. Left as it is.

**Still cog only:** page text and every page tool for the assistant with the setting off (read, find, follow, press,
fill, the reader), client certificates, the Diagrams editor, history and bookmarks, downloads through `browser.download`,
the tab bar (pins, sleeping tabs).

**Not done:** texts the model reads still describe cog as OSYR's browser (tool descriptions and hints of
`browser.open`, `app list`/`app run`); help.md, the website and ARCHITECTURE.md still say the Falken browser is the
default and Super+Shift+B uses a free workspace (to update before the release). **Not tested:** a real desktop or a
booted image (the placing on workspace 2, the hand-over with a real Firefox, a GIO program's link).
Tests use stand-ins (`otherbrowser_cases.py`, `otherbrowser_engine_cases.py`).

## Night test of 25 Dec 2026: tab bar checks

The click after a new session is now tried up to 5 times (the bar may not have painted yet: probable cause, not yet
seen in a VM); "+" and Ctrl+T are skipped when no tab is on show.

## An address opens in the running Firefox with the setting off ("person-open", 25 Dec 2026)

A link clicked in another program, Super+O or `osyr browser open` while Firefox runs now opens a new tab with
`browser.engine.firefox` off too. The link takes Firefox's host open-only then (nothing of Firefox is kept or passed
on) and serves the new control request "person-open" only to the launcher started with `--open`, `--link` or an address
alone (docs/OTHER-BROWSER-PHASE-B.md 1.3, docs/SECURITY.md). The launcher uses it in both states of the setting. Tests: `tests/otherbrowser_b_cases.py`, `tests/otherbrowser_cases.py`, with stand-ins.
**Not tested on a real desktop.**

## The browser asks more (26 Dec 2026, "press-guard")

The words that make a button spend, send or delete cover the seven languages. With Firefox as the engine every press
and every tick or option asks, and a tab switch or close counts as a change. After a page is read from a Firefox tab,
an address with a query or fragment, or on another site, asks for the rest of the conversation (docs/SECURITY.md,
section 11). Tests: `browser_cases.py`, `otherbrowser_engine_cases.py`, with stand-ins. **Not tested on a real
desktop.** Buttons that grant ("Allow") or stop ("Reboot") are asked too, each with its own sentence; downloads and tab lists
are under the Firefox rule, and a resumed conversation keeps it.
After an independent review: links are judged by their words and address, only the element's own words count, a word
counts only as the label's action, the Firefox rule covers every tool call with an address, `look` at a Firefox window,
scheme and port, and every way a conversation is loaded; a tab number is bound to the list shown.
After a second review: a tab switch or close on Firefox is always asked; the note about the last chat and `memory chat`
bring the saved record; a button's risk word counts anywhere (links keep the action rule); addresses without a scheme,
one question per call, an agreed address not asked again.

## A paste never answers in the call window (26 Dec 2026)

The call window asks the terminal to mark pastes and reads key by key (`privatecli.Keys`): a paste is dropped whole,
also split across reads or without its end mark (3 s with no byte ends it), and the window says so. That covers admit,
verify, remove, the share picker and h/m. The mode is put back on every way out. A terminal that marks nothing (TERM
dumb) is read as before. Cases in `tests/editkeys_cases.py` (pty); **not tried on a real desktop or a built image.**
After review: a paste ends at its end mark, after 3 s with no byte (`editkeys.PASTE_QUIET`; foot may wait 2 s for each
piece) or 6 s after its start mark whatever arrives (`PASTE_MAX`); when time ends it the person is told and what comes
next is typed. The same in `editkeys.fresh`, the typing during a turn, `osyr-ask`, the call window and the vault's
single-key windows, which now ask the terminal to mark pastes (the master-key field does not: pasting there still works).
An unfinished escape sequence no longer hides a paste's mark.

Known, not fixed:
- A slow paste from a terminal that sends no marks still answers `yesno.typed`.
- Where GNU readline reads the line (the chat's prompt and questions, `yesno.typed`), a paste whose end mark never comes
  is waited for with no bound, and Ctrl+C did nothing while it was (pty, 26 Dec 2026). `osyr-diag`'s `read -e` is bash's
  line editor and was not tried.

## Hardware test: the sound needs a real click (26 Dec 2026)

`web-audio` failed in the night test with `NotAllowedError`, and would have on any laptop: since 9 Dec the test
pressed "Play sound" with `osyr browser press`, a script's click, and the browser starts sound only after a person's.
The person is now asked to click it (90 s); not clicked is `skip`, not a failed sound, and `--auto` records `skip`
("needs a person's click"), which `vm-checks.sh` accepts. The browser's autoplay policy and the press are unchanged.
Cases in `tests/browser_cases.py` (`hwtest_first_start`). Not verified on a VM or a laptop: the real click, the sound.

## `osyr release sign` (26 Dec 2026)

The maintainer's computer runs OSYR, so the image carries the signing script: `post-build.sh` installs
`scripts/sign-release.sh`, the only source, as `/usr/lib/osyr/sign-release.sh` (a change to it arrives with a new image,
not with a code update: `update.IMAGE_PATHS`). `osyr release sign` (`osyr/release.py`) runs it with the same arguments
and environment (`OSYR_KEY`). For the person at a terminal: `USER_ONLY` otherwise, and the chat does not run it. The shell guard refuses running the
command or the script however it is written (`shellguard.signing_run`, in the account reader) and `ssh-keygen -Y sign`
(no "always" for `ssh-keygen`); reading the script is free; other ways to sign ask. So the key's passphrase is what
protects it (docs/SECURITY.md). No usage line, list of choices or help names the command, for anyone
(`cli.UNLISTED`; only typing it reaches it, and `osyr release` alone or with a wrong word answers with its own usage):
the model reads those lists (the sealed comparison of `tests/browser_sealed_cases.py`). Shell completion, the person's,
keeps it. Also from the review: the key is looked for only in `~/.ssh` (one in `~/osyr-keys` stops the
script with the command that moves it). The shell and file tools still refuse `~/osyr-keys`; the box does not cover it:
that would make the folder in every home and remake every box. The file tools refuse a private key by its first line
wherever it is (the shell does not: names, not contents), command lines get no `SSH_AUTH_SOCK`, and no "always" is saved
for `ssh-keygen`, `ssh-add` or `gpg`. Cases: `tests/version_cases.py`, `tests/shellguard_cases.py`, `tests/zones_cases.py`. Not verified
on an image or with a real key.

## Firefox's daily check without a network (26 Dec 2026, v0.76.0)

Real failure, two mornings running: the persistent timer caught up before Wi-Fi resolved names, and a red notice
followed although the day before was good. Now the run retries network failures (about 10 minutes for the timer, one
short retry for a person), the notice for them waits for 48 h without a good check or 3 failed daily runs, and only that
notice is withdrawn after a good check (before, nothing withdrew notices). Signature, hash and certificate failures are told at once. Tests:
`tests/otherbrowser_cases.py` (network_cases, notice_cases). Not yet seen on a real computer.

## Firefox opens again at login (26 Dec 2026, branch `restore-fx`)

The owner's report on v0.75.0: after a log-out the terminals and the assistant's windows came back, Firefox did not
(it restores its tabs only once somebody opens it). `osyr ui restore` now keeps a third kind, `browser`: that it was
open and each window's desktop, order, floating, full screen and focus. At login, after the others, its launcher is
started once (quiet, no address) and the windows Firefox reopens go to their desktops in the order they came. Not
installed any more: dropped quietly. After review: the browser is never a window "that could not be opened", terminals
and views are finished before it, its phase is 40 s at most, the restore's start shows no notice, and the log-out
writes its marker before it closes Firefox (the session was saved without the browser when the closing took over 10 s).
Cases in
`tests/restore_cases.py` (stand-ins); checks in `tests/vm-checks.sh` (not run). **Not tried on a real desktop**: that
Firefox reopens its windows in the order the kept ones are matched, the focus while they appear, a slow first start.

## The browser answers inside the host's limit (26 Dec 2026, branch `slow-open`)

In a slow emulator (no KVM), on v0.75.0 and v0.76.0, `osyr browser open … --new-tab` answered `APP_ERROR` "the
application did not answer within 30 s": the waits of one call (the link, the tab's scope, its window 10 s, the page
20 s, the reader) added up past the host's limit. Now one call has 25 s for all of them (`CALL_WAIT`,
`browser_app.py`), and after an open, a follow, back, forward or reload a reader that has not answered is
`PAGE_NOT_READY` (read again). After review: only waits for an answer are cut at 25 s; what changes a page,
a tab or the browser is sent when its whole wait still ends before 28 s and is then waited for whole (else it is said
as not done, never as a page coming), a dead engine is still said,
and an unchanged page is never given as the new one. `osyr-hwtest` records the hint of a failed web-open and `vm-checks.sh` prints the
browser's logs. Not covered: the waits of starting Firefox, the tab's scope (20 s), autofill's wait for the vault (100 s), and a call that waits
for the list of tabs while another holds it. Cases in `tests/browser_cases.py` (stand-ins); not yet run in a VM.
## Sound state after the home opens: the check (26 Dec 2026, branch `sound-after-unlock`)

A v0.75.0 report showed WirePlumber's "failed to create directory ... Required key not available" at login. The first
instance still starts with the person's user manager, before the home opens; since v0.73.0 `osyr-user-units` restarts
it once (docs/MULTIUSER-PLAN.md 2.3.2), so that line alone is expected. No code change. New checks in
`tests/vm-checks.sh`: a login after the lock ends with a healthy WirePlumber (`home-sound-state-after-unlock`), and
[sound] no longer passes on an unreadable journal. Not run in a VM; not confirmed that the report's machine restarted it.

## v0.77.0 (published 31 Dec 2026): the first fixes (27 Dec 2026, `next-77`)

Prepared as v0.76.1, which was cancelled and never published: these fixes shipped in v0.77.0 (31 Dec 2026). The plan
for the rest of v0.77.0 (cog removed, one browser) is [FIREFOX-MAIN-PLAN.md](FIREFOX-MAIN-PLAN.md). Decided on
27 December: the browser ships inside the image as "OSYR Browser", built by us from Mozilla's Firefox ESR source in the
Sunday build and signed with the release. Measured: 29 min 13 s to build and 4 min 08 s to package (81 MB; 315 MB
unpacked). None of it is in an image yet. Besides the two sections above (the browser's time limit, the
sound check):

- **Installer** (`night-77`): the copy leaves out this start's temporary folders and journal; the state services
  rewrite is copied apart, again when a file vanishes; an encrypted installation makes and hides every private folder
  before the copy, also one that does not exist yet (before, the model's cache made during the copy could reach the
  clear root). Cases in `tests/install_cases.py` (stand-ins); **not tried with a real installation or in a VM**.
- **Private calls**: a call that ends before the other side's proof says it ended before it was verified
  (docs/SECURITY.md, "Verified contacts"). Cases in `tests/callprivate_cases.py`.
- **Questions**: the quiet time before a question is 350 ms, longer than the keyboard's repeat delay (`editkeys.QUIET`,
  `osyr-diag`'s reader). Cases in `tests/editkeys_cases.py`.
- **Known issue, not fixed here**: since v0.62.0 a call invitation answered from the mail ring does not connect (the
  mailed link opened in a browser does).

## OSYR Browser in the image: stage 1 in code (28 Dec 2026, `next-77`)

Stage 1 of [FIREFOX-MAIN-PLAN.md](FIREFOX-MAIN-PLAN.md). **Code and tests only: no image with it has been built or
booted, `tests/vm-checks.sh` has not been run on it, and nothing was tried on a real machine.**

- **Recipe** (`browser-build/`): Firefox ESR 153.9.0 source built as OSYR Browser; signatures required except in the
  browser's folder, no DRM, no API keys, previous tabs reopened. Built in a container on the build server; PGO not
  measured.
- **Image:** `package/osyr-browser` (the tarball, pinned by hash, in `/usr/lib/osyr-browser/`) and
  `package/osyr-browser-ext` (our XPI); `post-build.sh` and `scripts/check-osyr-browser.py` check the folder.
- **System:** launcher and link trust the one folder of root's; policies in `/etc/osyr-browser/`; the updater, its
  timer, account units and sudo rule are gone; `osyr update browser status|notice`; old after 35 days; same profile.
- Cases in `tests/otherbrowser_cases.py`, `tests/osyr_browser_pkg_cases.py` and others (stand-ins).
- **Added after (tests with stand-ins only):** Super+Left/Right change tab in OSYR Browser (`osyr/tabkey.py`);
  `/home/.osyr/firefox` removed once the version is kept (`osyr/oldfirefox.py`); `publish.sh` uploads the browser's
  pinned files. Tabs not coming back after a power-off in v0.76.0: nothing turned Firefox's "reopen" setting on; the
  build's default does.
- **Owed:** the licence file and libonnxruntime's RUNPATH in the recipe; the Sunday build of the browser; the rest of
  stage 2 and stages 3 to 6 (cog is still in). To try on a laptop: log-out, power-off and restart with two windows and
  several tabs; Super+Left/Right with Super held.

## Stage 5: the earlier browser removed from the code (30 Dec 2026, v0.77.0 in preparation)

Stage 5 of [FIREFOX-MAIN-PLAN.md](FIREFOX-MAIN-PLAN.md): OSYR Browser is the only browser. **Code and tests only: no
image with it has been built or booted.**

- **Removed:** cog's engine in the browser application (tabs, scopes, placement), the tab bar (`falken-tabbar`, tab
  strip, icons, `falken-tabs`), cog's ten patches and its web extension, the file chooser (`osyr-file-pick`), the
  certificate helper (`osyr-vault-cert`) and the vault's old `certificate` request, `osyr-web.slice`, the
  `osyr browser engine` switch, the keys Super+Shift+O and Super+Shift+P, and the second browser entry in the list of
  applications. `browser.open` with only the browser's name opens it, and it can be moved to any desktop.
- **The link** lives as long as the browser runs, so filled passwords stay masked.
- **Two security fixes from the independent review:** reading a window aloud takes no picture while the screen is not
  to be pictured (code `A11Y_HIDDEN`), and the yes to see the tab list ends when another browser is accepted.
  `NO_SCREEN` is kept for a call with no graphical session.
- **Not carried over:** the earlier browser's open tabs. Its profile folder and `history.tsv` stay on disk for one
  version.
- **Owed:** stage 6 (WPE and cog out of the image: `external.mk` and the defconfig still name them, so no image builds
  until then); read aloud of a web page as text; a memory limit for the browser; `tests/vm-checks.sh`; a real laptop.
