# Traces: what every tool leaves for the problem report

7 Dec 2026 · Carlos Carrillo

**The rule** (the owner's, 7 Dec 2026): every tool leaves a trace. When something fails on a real laptop, the report that `osyr-diag` (or `/report` in the chat) sends must already say which tool ran, how it ended and, if it crashed, where; nobody should have to ask the person what happened.

**And the other rule**: a trace never holds what is the person's: no password, mail body or address, spoken words, page text or address, file content, note or event; a path of the person's only as its file name, or not at all.

## Where traces go

| Log (in `~/.local/state/`) | Written by | What one line holds | Sent by osyr-diag |
|---|---|---|---|
| `osyr/tools.log` (+ `.old`) | `osyr/trace.py` (new): the `osyr` command line for every command, push to talk, the screenshot key, the session, first start, the report itself | `{t, tool, event, code, seconds, detail}`: the command's own words (`box install`), ok/fail/crash/interrupted, the result code or `EXIT_n`, seconds, and a short detail the caller writes (a count, `wtype exit 1`, the frames of a crash: `box.py:412 make ; OSError`) | yes, whole (SENT_LOGS) |
| `osyr/chat.log` (+ `.old`) | `osyr-chat` | provider, timings, every tool call of the assistant with its code; now also each slash command's exit code and seconds (`slash`) and `/voice`'s outcome; since 8 Dec, `interrupted` (`by: key`, Ctrl+C while the model writes; `kept`: the turn's steps stay in the conversation) | yes, whole |
| `osyr/apps.log` (+ `.old`) | `osyr-chat` / the agent, for each call to a Falken application | app, capability, code, seconds the program took, `waited` (the rest of the call, such as the person's answer, when 1 s or more), where it crashed | yes, whole |
| `osyr/sway.log`, `gpu.log`, ... | `osyr-session` | sway's output, and with it the stderr of everything sway starts (keys, the bar) | yes, whole |
| `falken/views.err`, `browser-link.err`, `browser-engine.err` (+ `.old`) | Falken (new): what a view's window, the browser's link and its engine write on stderr; a view's crash writes its traceback here | free text: stays on the computer | only the shape of each traceback (file, line, function, kind of error) in `apps/errors.txt`; without a traceback, only how many lines |
| `falken/browser-link.log` (+ `.old`) | Falken's browser link (new) | fixed words: `start`, `end`, `page_linked` (a page load reached the link), `page_refused` and `ask_failed` with why | only the counts per event, in `apps/browser-link.txt` (NEVER_SENT_LOGS) |
| `falken/mail.log` (+ `.old`), `falken/mail.err` | Mail (8 Dec 2026), every step with the network: the server's name looked up, each connection (IPv4 or IPv6), the encryption, the greeting, the login, the folders, each folder's list and batches; the background copy; `osyr mail check` | `{t, pid, run, event, step, folder, s, n, error}` and a few fixed words (family, TLS version, the provider's word: gmail, icloud, other): never an address, a server's name, a subject or a password. `slow` names the step a call stopped waiting in | `apps/mail-steps.txt`: the last 120 lines, each field checked again and rebuilt by `appsdiag.mail_steps()` (the file is in NEVER_SENT_LOGS); `mail.err` only as the shape of a traceback in `apps/errors.txt` |
| `falken/photos.log` (+ `.old`) | Photos' editing (8 Dec 2026): every `edit`, `revert` (undo) and `compare` | `{t, event, code, s, ops, w, h, kb, format, from_format, gps, steps, engine, error, where}`: the kinds of edit asked (`crop,light`), the copy's size and format, whether the location was kept, removed or absent, Pillow's version; a crash's kind and file:line. Never a photo's name, a caption or a place | `apps/photo-edits.txt`: the last 120 lines, rebuilt field by field by `appsdiag.photo_edits()` (the file is in NEVER_SENT_LOGS); `apps/summary.txt` adds how many photos have edits and the editing engine (`pillow 12.0.0` or `missing`) |
| `falken/office.log` (+ `.old`) | The office's own drawing (8 Dec 2026): a sheet's chart put on a slide (`chart_ref`), drawn as SVG and PNG, the slides drawn for the screen (`show`, `slide_png`, and `pdftoppm` when it fails and the drawing falls back), the PDFs of slides and sheets, each export (`engine` python or libreoffice) and LibreOffice's failures | `{t, pid, event, step, engine, kind, format, why, app, s, pages, bytes, n, of, chars, points, cells, pictures_lost, layout_s, error}` (events ok, fail, fallback, and since the review of 8 Dec 2026 `trim` when a slide read from a file is cut before it is drawn and `refuse` when a sheet is too big for its PDF; `pictures_lost` counts the pictures a PDF could not carry, `of` the points a chart had before it was averaged): fixed step names, short lowercase words, numbers, an error's class; never a title, a text, a value or a file's name | `apps/office-steps.txt`: the last 120 lines, each field checked again and rebuilt by `appsdiag.office_steps()` (the file is in NEVER_SENT_LOGS) |
| `falken/news.log` (+ `.old`) | News (8 Dec 2026): every feed fetched (`fetch`, with its source's catalogue key or `custom`, seconds, stories, bytes, redirects, the HTTP status or error class when it fails, `slow` when it did not answer in time), each briefing (`brief`: sources read and failed, sections, whether it was the prepared one, new stories, `topic` yes/no), the changes of settings (`add`, `remove`, `section`, `daily`, `alert`, `put_back`, with counts), `open`'s result code, the minute timer's `prepare` and `alert` checks and their notices, `check` | `{t, pid, run, event, step, s, n, source, kind, bytes, sources, failed, sections, prepared, new, alerts, code, error}`: fixed step names, numbers, a catalogue key, a result code and an error's class; never a headline, an address, a custom source's name or the words of an alert or a topic | `apps/news-steps.txt`: the last 120 lines, rebuilt field by field by `appsdiag.news_steps()` (the file is in NEVER_SENT_LOGS); `apps/summary.txt` adds how many sources, sections and alerts and whether a daily briefing is set |
| `falken/weather.log`, `falken/maps.log` (+ `.old`) | Weather and Maps (8 Dec 2026): every call to Open-Meteo (`geocode`, `forecast`; `cached` yes/no), the morning line of the news briefing (`line`), the changes of the home place (`home`, `morning`, `forget`), and for Maps every Nominatim search (`search`, seconds, how long it waited for the one-request-a-second rule, `cached`), each route (`route`, with `mode` walk/car/bike), and each opening in the browser (`open`) | `{t, pid, run, event, step, s, n, error, cached, status, code, mode, waited}`: fixed step names, counts, seconds, an error's class, an HTTP status. **Never a place, an address, a coordinate or a word the person said** (`weather_net.trace` drops anything that is not a number, a code or one short lowercase word) | yes: rebuilt by `appsdiag.places_steps()` into `apps/weather-steps.txt` and `apps/maps-steps.txt` |
| `share/falken/audit.jsonl` | the Falken host, every call | arguments and the person's request too | only the fixed fields, in `apps/host-log.txt` |
| system journal | the system's services (root) | | yes (`journal-*.txt`); it holds the user's services as well |

`tools.log` gives a timeline of which commands were used and when. That is metadata, accepted by design (the owner's rule: every tool leaves a trace); it holds no arguments, texts or values.

The brightness and volume keys keep repeating while held (holding a key still moves the level); each repeat writes a line, which the 256 KB cap of tools.log absorbs. Reading and writing the log is also safe against a FIFO or special file put in its place (and in the `.err` files of Falken): they are opened non-blocking and skipped unless they are regular files.

`osyr/trace.py` checks what it writes whoever calls it: a tool or a code that is not a plain word becomes `?`; the detail loses any web address (`<url>`), mail address (`<address>`) and folder (a path keeps its file name only), is one line and at most 200 characters. The log moves to `.old` past 256 KB, so the two stay under 512 KB. It is opened without following a link, mode 0600, and a write that fails is skipped (a trace never costs the tool its work). **Run as root it writes nothing**: root's home is not the person's, and root must not write into a folder the person owns; the chat logs the slash commands that run as administrator, and services are in the journal. Shell scripts call it through `/usr/lib/osyr/osyr-trace TOOL EVENT [CODE] [SECONDS] [DETAIL]`, which always exits 0.

## The audit (7 Dec 2026)

Before this work, **26 of the 46 rows below had no trace in the report on at least one of their paths** (marked *none*): the 12 spaces of the `osyr` command line left one only when the chat ran them (nothing from a terminal, a key or a timer), 9 (in bold) had none at all, and the rest were the report itself, a mistyped or crashing command, and the session keys. 5 of the 9 could also fail without the person seeing anything (push to talk's recorder, the screenshot key, a view's window, the browser's link and engine). Every row now has a trace, except the two that stay as they are on purpose (local slash commands, the menu and help keys) and those under "Left as they are".

"Error reaches the person" says whether a failure is shown or said to whoever is in front of the computer.

### The `osyr` command line (every subcommand)

All of them go through `cli.main`, so one change covers them all, from a terminal, from the chat (which runs `osyr ... --json`), from the keys in sway (brightness, volume, mute) and from the sync timer.

| Tool | Before | Now | Error reaches the person |
|---|---|---|---|
| `osyr ai` (status, list, add, use, models, pair, look, advise, gpu, local, usage, second, remove) | none from a terminal; from the chat, its code in chat.log | tools.log, every run | yes: the JSON result or its text |
| `osyr app` (list, run, stop, type, key) | none from a terminal; chat.log from the chat | tools.log | yes |
| `osyr audio` (status, volume, mute, mic, test, voice ...) | none (the volume keys: nowhere) | tools.log | yes in a terminal; from a key, only the bar shows the level |
| `osyr backup` (run, restore, status) | none | tools.log | yes |
| `osyr box` (status, install, remove, search, list, run, update, upgrade, **convert**, reset) | none from a terminal | tools.log, with the crash frames | yes |
| `osyr bt`, `osyr disk`, `osyr files`, `osyr memory`, `osyr doc` | none from a terminal | tools.log | yes |
| `osyr call` (a call, answer, hangup, mute, hold, dtmf, status, history, account) and `osyr-calld` (the service: start, register, incoming, dial, answer, established, ended, echo-cancel, baresip) | none from a terminal; the service: tools.log only | tools.log: `call <step>`, its code (`OK`, `SIP_486`, `REGISTER_401`, `CALL_NO_ECHO_CANCEL`...) and seconds; never a number, an address or a name (those are in the person's own history, `~/.local/share/osyr/call/history.jsonl`, not sent) | yes in a terminal; the service's errors as desktop notices (registration failed, missed call) |
| `osyr net` (status, **firewall**, wifi scan/connect/disconnect) | none from a terminal | tools.log | yes |
| `osyr remind` (add, list, cancel, fire, restore, agenda) | none (`remind restore` at login: nowhere) | tools.log | yes; `restore` at login is only in the log |
| `osyr share` (send, receive, stop; 8 Dec 2026) | new | tools.log: the command's run (`share`), then, when the share ends (also when it ran detached from the chat), `share send` or `share receive` with how it ended (`SHARE_DOWNLOADED`, `SHARE_EXPIRED`, `SHARE_STOPPED`, `SHARE_PROBED`, `SHARE_FINISHED`), its seconds and a detail of counts only (`files 2 bytes 4300000 sent 4300000 downloads 1 refused 0`; `received 3 bytes ... refused 0`); never names, addresses or the token. The firewall helper runs as root and writes nothing | yes |
| `osyr sync` (on, add, join, **now**, devices, forget, off) | none; `sync now` from the timer: journal only | tools.log and the journal | yes in a terminal; the timer's only in the logs |
| `osyr sys` (status, selftest, thermal, power, sudo) | none | tools.log | yes |
| `osyr ui` (brightness, lock, screenshot, display) | none (the brightness keys: nowhere) | tools.log | yes in a terminal |
| `osyr update` (code, image, apply, undo, notify) | as the person: none; as root (`/update`, the timer): journal | as the person: tools.log; as root: chat.log (`slash /update`) and the journal | yes |
| `osyr web` (open, read, go, click, fill, back, status, close) | none from a terminal | tools.log | yes |
| `osyr <falken app> <capability>` (notes, agenda, music, photos, mail, browser, documents, sheets, slides, diagrams) | the host's audit.jsonl (fixed fields in the report); apps.log only from the chat | tools.log too (`notes add`; the capability only when the application knew it) | yes |
| A mistyped command or a crash inside one | none: the crash's message went to the screen only | tools.log: `USAGE`, or `crash` with the frames | yes |

### The chat (`osyr-chat`) and its slash commands

| Tool | Before | Now | Error reaches the person |
|---|---|---|---|
| The assistant's tools (osyr, shell, look, clipboard, write, remember, applications) | chat.log (`tool`, with code), apps.log for applications | the same, and each `osyr` command also in tools.log | yes, through the assistant |
| `/update`, `/install`, `/gpu on/off`, `/model get/use/remove` (run as administrator) | **none** | chat.log `slash`: exit code and seconds; the journal | yes, in the window |
| `/report` | **none** | chat.log `slash`, and osyr-diag's own outcome in tools.log (`report`: ok or `CURL_n`) for the next report | yes |
| `/pair`, `/ai ...`, `/gpu` (status), `/model` (list) | chat.log only when switching provider | chat.log `slash` (`/pair`, `/ai advise`); the `osyr` commands in tools.log | yes |
| `/voice` (record until Enter) | **none**; a recorder that could not start crashed the chat; a dead recorder was "too short" | chat.log `voice`: code (OK, SHORT, ALREADY_RECORDING, RECORDER_DIED, RECORDER_FAILED, TRANSCRIBE_FAILED, NOTHING_HEARD), language, never the words; since 8 Dec the same timing as Super+Space (`held_s`, `audio_s`, `first_s`, `stop_s`, `queued_s`, `text_s`, `whisper`) | yes, and says which |
| `/look` | chat.log (`look`) | unchanged | yes |
| `/talk`, conversation mode | — | chat.log `talk` events (branch `talk-diag`); since 8 Dec also `level` with `clipped_pct`, `utterance` with `cut` (silence, max) and `floor_db`, `vad` drops with their `reason` (short, noise, short over the voice), `unclear` (a transcription of one or two letters, never sent to the model: `chars`, `said`), `language` (detected, how sure, the hint and the one used, `reread`, `ms`; never the words), and `echo-cancel` `line: stopped` with the canceller's exit code and last lines before `off`. Since the evening of 8 Dec (branch `miclevel`): `mic-level` (`lowered` with `by` pipewire or amixer, `control`, `old`, `new`, `clipped_pct`, `peak_db`, `hardware`; `after` with the clipped % before and after; `settled`; `raised` and `not-raised` when speech stays under -30 dB; `cannot` with `why`; `restore`, of a chosen level only), `echo-level` (each sentence's start: the echo in dB under what is played, `loud`, `signs`) and `barge-in-off` (after two loud sentences; with the canceller only once the echo showed), `stt` `in_a_row`, `switched` fast or `line: too slow`, `whisper` `did not start again`, `barge_in` with `why` (voice, short, words), `stt` `SttTimeout` past the utterance's budget, `stt-loop` `skipped`, `tts` with `why` (chosen, auto-slow, auto-fast, no-voice), `tts-engine`, `speed` with `tts` (Piper's measure). Push to talk: `mic level` lines in tools.log, and `voice stop`'s detail says how long the key was held | "I did not understand that" (said and shown, at most every 20 s); "the microphone is too loud" when it clips and its level could not be lowered; "I lowered the microphone's sensitivity" once; "understanding that took too long" |
| spoken replies and notices (`voice.speak`) | /dev/null | tools.log `voice speak` | — |
| `/clear`, `/help`, `/history`, `/resume`, `/permissions`, `/exit` | none | unchanged: local, cannot fail in a way worth a trace | — |

### Keys and programs of the session

| Tool | Before | Now | Error reaches the person |
|---|---|---|---|
| Super+Space push to talk (`osyr-voice start/stop`) | **none**: a recorder that could not start or died recorded nothing, silently; a failed transcription went to sway.log only | tools.log `voice start` / `voice stop`: code (OK, SHORT, NOT_RECORDING, ALREADY_RECORDING, RELEASED_FIRST (a quick tap whose release ran first), RECORDER_FAILED, RECORDER_DIED, TRANSCRIBE_FAILED, NOTHING_HEARD, NO_CHAT), seconds; since 8 Dec (`osyr/ptt.py`) the start says `key to recorder` (osyr-voice's own start-up), `first audio` (from the recorder's start to its first audio on disk) and which whisper will read it, and the stop says `held` (from the recorder's start to the release) against `audio` (what was kept), `queued` (waiting for the press before), `to text`, `whisper warm/loaded/talk/cli` and the language. `voice server`: the whisper-server kept loaded after a press, when it ends (`end idle`, `SERVER_DIED`, `SERVER_NO_ANSWER`), with its load time, threads and nice (4, as conversation mode's); never ended while a transcription runs. `voice speak` `skip VOICE_MIC_OPEN`: an answer not said because a recording was running | now a notice for RECORDER_FAILED, RECORDER_DIED and TRANSCRIBE_FAILED; NO_CHAT was already spoken |
| Super+Ctrl+Space dictation (`osyr-voice dictate`) | **none** (notices only) | tools.log `voice dictate` (also TYPING_FAILED with wtype's exit code) | yes, notices |
| Super+Alt+Space (`osyr-voice talk`) | — | **not in this work** (branch `talk-diag`) | — |
| Print (`osyr-screenshot`) | **none**: grim's failure only in sway.log, nothing on screen | tools.log `screenshot` ok/fail; a notice when it fails | now yes |
| Super+O (`osyr-web-prompt`) | none for the prompt; a failed `osyr web open` was shown | `osyr web open` in tools.log | yes (notice) |
| Super+F1 (`osyr-help`), Super+Return, Super+D | none | unchanged: a terminal or a menu that opens or not, seen at once; their errors in sway.log | yes |
| Super+C (`osyr-chat`) | chat.log `start` | unchanged | yes |
| Super+Ctrl+L, idle lock (`osyr-idle`, swayidle, swaylock) | sway.log | unchanged | the screen locks or not |
| The bar (`osyr-status`) | sway.log (its traceback, if it dies) | unchanged | the bar stops updating |
| Session start (`osyr-session`, sway) | gpu.log, sway.log; `osyr-skel-sync` errors swallowed (`\|\| true`) | tools.log `session` (sway's exit code and renderer), `skel-sync` when it fails | the tty says sway's code |
| First start (`osyr-firstboot`) | the done flag only | tools.log `firstboot`, written only on a real first run (not when the done flag makes it return early, so not at every login): `ok` with detail `finished`, or `fail` `STEP_FAILED` naming each step that failed and its error class (`set_timezone OSError`), or `EXIT_1`; never a value typed or an error's message | yes |
| `osyr-hwtest` | its own `hwtest/last.txt`, `last.json` (sent) | unchanged | yes |
| `osyr-diag` / `/report` | none of its own outcome | tools.log `report` ok or `CURL_n` | yes |

### Falken applications (usr/lib/falken)

| Tool | Before | Now | Error reaches the person |
|---|---|---|---|
| Every call (from the chat or a terminal) | the host's audit.jsonl; apps.log from the chat, with the crash frames | also tools.log from a terminal; a start failure (`APP_BROKEN`) is a code there and in apps.log (audit.jsonl has only calls that ran) | yes, the result code |
| A timeout of an application from the chat | chat.log (`TIMEOUT`) | unchanged | yes |
| A view's window (`falken.view` in foot) | **none**: its stderr went to /dev/null and its traceback vanished with its terminal | `falken/views.err`; the report has the frames in `apps/errors.txt` | the window closes |
| The browser's link (`browser_link.py`) | **none**: stderr to /dev/null, no record of refused pages or failed requests | `falken/browser-link.err` (crash frames to the report) and `browser-link.log`: start, end, page_linked, page_refused, ask_failed with why (counts in `apps/browser-link.txt`) | the capability answers PAGE_NOT_ANSWERING |
| The browser engine (cog) | **none**: stderr to /dev/null | `falken/browser-engine.err`: the report has only how many lines (WebKit's messages can name pages) | the window shows it |
| The office's drawing (Slides' `show`, `export pdf`, a sheet's chart on a slide; Sheets' `show` and `export pdf`) | — (new on 8 Dec 2026: before, LibreOffice in the box made the PDFs and pictures, traced as `osyr box convert`) | `falken/office.log`, every step with its engine and seconds; `apps/office-steps.txt` in the report | yes: the code, and why (a presentation from elsewhere still needs LibreOffice, and the answer says so) |
| Mail with the network (`mail recent`, `find`, `move`, the background copy) | **none**: a call that took longer than the host's 30 s ended as APP_ERROR "did not answer in time" (8 Dec 2026, a first Gmail inbox) | `falken/mail.log`, every step; a call answers by 20 s itself with `SERVER_SLOW` and the step it was in; `osyr mail check` shows each step and its seconds | yes: the code and the step, in words |
| News (`news brief`, the sources, the daily briefing and alerts from the minute timer, `osyr news check`) | — (new, 8 Dec 2026) | `falken/news.log`, every step; the minute timer's crash in tools.log (`news crash TICK_FAILED` with its frames; `news fail TICK_TIMEOUT` when News took over 45 s and was ended) | yes: the code and a sentence; `osyr news check` shows each source's result and seconds |
| Weather and Maps (`weather forecast`, `now`, `set_home`, `maps lookup`, `route`, `open`) | — (new, 8 Dec 2026) | `falken/weather.log` and `falken/maps.log`, every step: a failed service says its class (`NO_NETWORK`, `TIMEOUT`, `SERVICE_ERROR`, `RATE_LIMITED`, `NOT_FOUND`, `NO_ROUTE`) and the HTTP status; never a place | yes: the code and a sentence |
| Photo editing (`photos edit`, `compare`, undo) | — (new, 8 Dec 2026) | `falken/photos.log`, every call, a crash with its frames; the window's own repeated calls are not traced | yes: the code and a sentence (`NO_ENGINE` without Pillow, `NOT_POSSIBLE` for a face, `CANNOT_WRITE`) |
| Mail account setup (`osyr mail account`) | — | **not in this work**: branch `report-ce40b0` | — |
| The browser socket check in `appsdiag.py` | — | **not in this work**: branch `report-ce40b0` | — |

### System services (root) and helpers

| Tool | Before | Now |
|---|---|---|
| osyr-llama, osyr-llama-vision(-proxy), osyr-power, osyr-zram, osyr-firewall, osyr-boot-ok, osyr-update-check, osyr-factory-check, osyr-growroot, osyr-diskwatch, osyr-automount@, crond | the journal (sent: `journal-boot.txt`, `journal-errors.txt`, `systemd-failed.txt`, `llama.txt`) | unchanged: the journal is their trace |
| `osyr-sync.service` (user timer) | the journal | the journal and tools.log (`sync now`) |
| `osyr-install` (from `/install`) | the terminal only | chat.log `slash /install` with its exit code |

## Left as they are, and why

- **Speaking aloud** (`voice.speak`, piper/espeak): now traced as `voice speak` in tools.log (engine, language, ms, exit code, the tail of its errors when it fails, never the text: error lines holding two spoken words in a row are dropped). `osyr-speak-done` writes it when the voice's process ends; no player or engine is traced at once (`VOICE_NO_PLAYER`, `VOICE_NO_ENGINE`, `VOICE_PIPER_INCOMPLETE` when it falls back to espeak because the model is damaged). The chat tells the person once: "The voice (piper/espeak) could not speak". Talk mode keeps its own `talk` tts/play records (it does not go through `voice.speak`).
- **The bar's sources** (`osyr-status` swallows a missing battery or network reading on purpose: it shows "?"), the brightness and volume keys' feedback beyond tools.log.
- **chat.log's `error` field** keeps up to 300 characters of a failed tool's `data.error`, which can name a file; it was there before this work and is worth a look of its own.
