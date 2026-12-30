# The next Falken applications: Agenda, Mail, Music and Photos

6 December 2026. The owner chose the three ("agenda, correo, música y fotos") as the applications after Notes. This is the
plan; the rules every application follows are in [ARCHITECTURE.md](ARCHITECTURE.md) ("Falken applications"): the
agent does the work, the user does not edit, the data are in standard formats the box can open, everything can be
undone, no fixed phrases.

They are developed in the Falken repository (`~/falken`, `apps/`) and copied into the image by
`scripts/falken-sync.sh`, as Notes is.

## Where each application stands (v0.47.0)

All are in the image and in `board/osyr/rootfs-overlay/usr/lib/falken/apps/`. Released in: Notes v0.39.0; Agenda
v0.41.0; Music, Photos, Mail, the Falken browser, Documents, Sheets and Slides v0.42.0; News, Diagrams and photo editing v0.45.0;
Weather, Maps, Videos and Contacts v0.47.0. The text below is the
plan as it was decided on 6 Dec; the sections on later applications say what each one decided. What the person
sees of each is in `help.md`; the plans of the browser, mail, the office, passwords, translation and the camera are
their own files in this folder.

## First: which tools the model is given (before any of the three)

Notes alone adds about 1,700 tokens of tools to the prompt (4 Dec). Four applications would be about 7,000: with
the rest of the fixed prompt, more than the 8,192 tokens the image's 4B is started with.
[ARCHITECTURE.md](ARCHITECTURE.md) left this to be decided "when the second application is written".

**What makes it hard is speed, not only size.** The tools are written at the very start of the prompt (the
template puts them in the system block). On the laptop of the hardware test the 4B reads 14 to 24 tokens of
prompt a second (MILESTONE-0.md): the fixed prompt is read once and kept (the warm-up and its saved slot), but a
change of the tools in the middle of a chat means reading the whole prompt and the conversation again, minutes.
So the candidates are judged on two things, the conversations they lose and the seconds they add:

- **A. Named or used.** Every tool of the applications named or used in the conversation, and one line for each of
  the others ("mail: the user's e-mail"). Changes the tools in the middle of a chat.
- **B. A first step that chooses.** Before the first answer the model is given only the list of applications and
  chooses one; the chat goes on with that application's tools, its prompt read once and saved to disk per
  application, as the fixed prompt is today. Changing application later in the same chat is the slow case.
- **C. One tool per application.** `agenda(action, ...)` with the actions listed in the tool's own description:
  the same tools in every chat, about 300 tokens an application. A tool per capability was chosen on 4 Dec because
  the untrained 4B picked a capability far better by a tool's name than inside the long description of the osyr
  tool; with training (the next round) the compact form may be learned. Measured untrained first.

The measure: Notes' wordings and the older families with Notes written each way (and a dummy second application
for A and B), 4B and Qwen4, and the seconds of prompt each way costs on the laptop's speed. The one that loses
fewest conversations within an acceptable wait is kept; if none is good enough untrained, C is kept for training.

**It depends on the pilot (6 Dec).** Training does not make the laptop read faster, but it can teach the compact
form and lets the descriptions be shorter (a trained model needs less explanation). If the pilot's fine-tuned 4B
passes the plan's gate, C is the way: measured untrained only as its starting point, then trained (the Qwen4 as
teacher on C, the 4B learning from it), and A and B are not built. If it does not pass, the three are measured.

**It did not pass** ([TRAINING-LOG.md](TRAINING-LOG.md), 6 Dec: the fine-tuned 4B learned the trained families and
nothing carried over to new ones), and the owner paused training until there are about twice as many kinds of task.
So C is measured untrained first (Lambda, 6 Dec, against the tool per capability of today); A and B are built
only if C loses conversations, since C is the smallest prompt and the same in every chat, the fastest on the laptop.

**C lost (measured 6 Dec, Lambda, Notes only, one run).** The 4B with one tool per application against a tool per
capability: Notes' wordings 78.4 % against 92.8 %, the older families with Notes 80.0 % against 90.0 %, all the
benchmark's families 74.4 % against 76.9 %. The Qwen4 does the same either way (wordings 98.5 % both; older
families 98.6 % and 94.3 %). So the tool per capability stays the default (`OSYR_APP_TOOLS=one` stays as an
option), and Agenda ships that way: its 8 tools make the fixed prompt about 6,000 tokens (about 4,600 before), read
once at the warm-up and kept; the laptop's context (16K or 32K) holds it. A and B are built before the third
application (Music and Photos), when the prompt would grow again.

**A and B built (6 Dec).** `OSYR_APP_TOOLS=named` (A) and `choose` (B) in osyr-chat: each application first as
one small tool, `use_<app>`, and its own tools (the same as the default form's) once the user names it, the model
calls `use_<app>`, or (B) a short first request, with no tools, picks it (the 35B picked right 6 of 6 on the VPS).
The benchmark leaves `use_` calls out of its checks. Measured on Lambda (run ab1, 6 Dec: the four forms, the 4B
and the Qwen4, Notes' and Agenda's wordings families).

**A wins with the 4B, all equal with the Qwen4 (run ab1, 6 Dec, one run).** Counted on the same conversations
in every form (three 4B runs stopped at their time limit), conversations passed:

| | each (today) | one (C) | named (A) | choose (B) |
|---|---|---|---|---|
| 4B, Notes and Agenda wordings (375) | 312 | 315 | 326 | 327 |
| 4B, older families (52) | 42 | 39 | 42 | 45 |
| 4B, all the families (520) | 332 | 384 | 393 | 381 |
| Qwen4, wordings (432) | 407 | 412 | 412 | 407 |
| Qwen4, older families (70) | 66 | 69 | 67 | 67 |
| Fixed prompt, tokens (4B, wordings) | 5,987 | 4,701 | 4,749 | 4,749 |
| Fixed prompt, tokens (Qwen4, wordings) | 5,855 | 4,569 | 3,380 | 3,380 |

A and B lose the fewest; B costs one more request before every first answer (seconds on the laptop) for no gain
over A, and A's prompt is the smallest and the same in every chat until an application is named. Where the 4B
still fails in every form: notes-change (5 of 24 under A), agenda-remind (14 of 24); the tool per capability
also failed notes-hide in every conversation (0 of 24), which the other forms pass. Logs:
`~/lambda-run/run-ab1/` on the VPS.

**A is the default (7 Dec).** `OSYR_APP_TOOLS` unset now means `named`; `each`, `one` and `choose` stay as
options. A benchmark run meant to compare with the older ones sets `OSYR_APP_TOOLS=each`.

**A remote llama.cpp server gets every application's tools (8 Dec).** The owner's chat with the VPS's 35B waited
150-350 s for answers of a few words right after `use_mail` opened Mail. The server's template (Qwen4, checked with
its `/apply-template`) writes the tools first, before the system prompt and the conversation, so a changed tool list
is the whole prompt read again (~10,000 tokens at ~35 a second). Under `named` and `choose`, a remote llama.cpp
provider with a context of 65,536 or more is given all the tools from its first request, the warm-up included
(`Agent.all_tools`): about 11,600 tokens more (1,071 with the use_ tools, 12,672 with all, measured with the
server's tokenizer), read once in the background and kept. The Qwen4 chose as well in every form (ab1). The local
model and the APIs that bill by the token keep the use_ tools. `OSYR_REMOTE_ALL_TOOLS=0` goes back to them.
Test: `cache-*` in `tests/agent_cases.py`.

**A list of tools that never changes: `fixed`, the default with a remote provider since v0.50.0 (9 Dec 2026).**
The owner's day with the VPS's 35B on 9 Dec: 8 whole reads of the prompt, 6 to 25 minutes each (about 104 minutes of
waiting), every one an application opened (a `use_` call, an application named in a message, or a hint naming
another application's tool: `contacts.find`'s names `mail.draft`, which opened Mail). all_tools was off: a cold read
of every tool was estimated at 2,097 s, over its 30 s. The cause, measured with the image's llama-server (b8117) and
the 4B: both models are hybrid (Gated DeltaNet layers with attention every fourth), and llama.cpp can keep a
recurrent state only for a prompt that grows at its end, or go back to one of the few checkpoints it saves near the
end of each prompt. A prompt that changes earlier is read whole ("forcing full prompt re-processing due to lack of
cache data", `n_past` 1,591 of 8,368 in common, cached 0). The tools are written first, so a changed list is the
whole conversation read again; moving them to the end would not help (the conversation after them changes too).

Under `fixed` (`OSYR_APP_TOOLS=fixed`, or unset with a remote provider) the tools sent are the same in every request: the use_ tools of
`named` and one more, `app_call` (`tool`, `args`). `use_<app>` answers with the application's tools written in its
result (name, description and parameters, as the list would have had them; never cut), and the model runs them with
`app_call`. An application named in the message gets its `use_` call and answer written after the message, as if the
model had made it; a hint that names another application's tool carries that tool's description in the same result
(only the tools named, not the whole application). Nothing before the end of the conversation changes, so opening
an application costs only its tools, appended: from 443 tokens (Weather) to 2,010 (Sheets), measured with the 4B's tokenizer, about what its tools added to the list under `named`. `app_call` is run as the tool itself (`run_tool`
unwraps it first): the same "no" is final, the same confirmations with the application's preview, risk, taint,
giving up and repeats, the same log line. Also, for the same reason: the local memory block of the system prompt
is the one the conversation began with (built again when something in it was forgotten, or older turns dropped); and forgetting older turns (a whole read) now goes down to 60 % of the
history's share at once, cutting the older turns' long results (a page, a news list) to 1,200 characters then, so
the next whole read is many turns away. In a context under 12,288 tokens the listed tools are written in fewer words.

Measured on the VPS with the image's llama-server and the 4B (CPU, about 30 tokens/s while busy), a scripted
conversation of 6 turns that opens Agenda (named), Contacts (use_, and Mail by its hint), the browser and News:

| | `named` (before) | `fixed` (after) |
|---|---|---|
| Fixed prompt, system and tools (local / remote) | 6,871 / 6,893 tokens | 7,032 / 7,054 |
| Requests of the 13 that read the whole prompt again | 5 (8,368, 10,311, 11,985, 13,210 and 15,415 tokens) | 0 |
| Tokens read after the first request | 60,476 | 7,856 |
| Seconds reading after the first request (4B, ~30 tokens/s) | 2,080 | 330 to 361 |
| Opening Agenda / Contacts (+ Mail's two tools by the hint) / the browser / News | the whole prompt each time | 1,614 / 1,740 + 788 / 1,093 / 1,276 tokens appended |
| The last request | 15,513 tokens | 14,932 |

At the 35B's 17 tokens/s those 60,476 tokens are about an hour and the 7,856 about 8 minutes. The other option
measured, every application's tools from the start (all_tools for every model), is a fixed prompt of 26,300
tokens: a cold read of 26 minutes on the VPS, and more than the laptop's 16K context. After the remote warm-up
(which a proxy only lets through `/v1/chat/completions`), the first question reads about 530 tokens again: llama.cpp
keeps its checkpoint some 512 tokens before the end of the warm-up's prompt.

Measured on Lambda (run ft1, 9 Dec, every wordings family and the Notes tasks): the Qwen4 70.7 % under `fixed`
against 69.5 % under `named` (932 conversations), the 4B 55.5 % against 63.0 % (724). So since v0.50.0 the form
follows the provider the chat really uses (after its reachability check, and again on `/ai` switches): `fixed` for a remote one, where it saves the long re-reads and scored as
well (three confirmation families lost a conversation: see MILESTONE-0), `named` for the local 4B (9 Dec). `OSYR_APP_TOOLS` chooses any form for every provider; chat.log's
`start` event says which form was chosen and why. Details: `docs/MILESTONE-0.md`, "The form follows the provider".
Tests: `fixed-*` and `trim-*` in `tests/agent_cases.py`, `fixed-*` in
`tests/turn_cases.py`.

## Agenda

- **What it does.** Appointments and reminders: "put the dentist on Tuesday at five", "what do I have tomorrow?",
  "move Thursday's meeting to Friday", "remind me an hour before". Recurring events ("every Monday").
- **Format.** iCalendar (`~/Calendar/agenda.ics`): Thunderbird, GNOME Calendar and any phone read it.
- **Reminders.** An event with a notice uses the notice of `osyr remind` (on screen and spoken). Built as one
  minute timer for all of them (`osyr remind agenda`, started at login), not a timer per event: the file can be
  changed by another program (a phone's sync), and a timer per event would go stale. `osyr remind` stays for short alarms ("in 10 minutes"); what has a date goes to the agenda.
- **View.** Day, week, a list of what is next; each line with its reference (`3`, `Tue 17:00`) so the user can
  point with words.
- **Confirmation.** Deleting an event; nothing else (it can all be undone).

## Music and Photos

One application or two is decided when it is written (they share the way they find files: `~/Music`,
`~/Pictures`, a USB stick).

- **Music.** "Play something by Serrat", "next", "louder", "what is playing?". Playback with GStreamer, which is in
  the image (formats to check: MP3, FLAC, Ogg, Opus). Playlists as `.m3u`. A player that keeps running after the
  command ends (the only part of an application that outlives a command: decided when it is written).
  **Status (6 Dec 2026).** Music is built in Falken (branch `music`: see "What Music decided" at the end of
  `reference/README.md`; ffmpeg plays, not GStreamer; `.m3u8` playlists; seven capabilities). In OSYR it is synced
  by `scripts/falken-sync.sh` (the list of applications there is the one to extend), has its section in the help,
  `tests/music_cases.py`, the benchmark's `setup.music` with its checks and ten wordings families
  (`music-*`). Real sound in the image has not been tested yet.
- **Photos.** "Show me the photos from the beach", "the ones from August", "make an album with these". Albums are
  folders or `.m3u`-like lists; the photos are never changed (copies for anything else). Dates and places from the
  files' own data.
  **Status (6 Dec 2026).** Photos is built in Falken (see "What Photos decided" at the end of `reference/README.md`;
  six capabilities offered: find, show, albums, album_add, album_remove, album_delete; albums are `.m3u8` in
  `~/Pictures/Albums`; pictures in the view, as sixel through ffmpeg, in the Falken host too). In OSYR it is synced
  by `scripts/falken-sync.sh`, has its section in the help, `tests/photos_cases.py`, the benchmark's `setup.photos`
  with its checks (`album ...`) and six wordings families (`photos-*`). OSYR's window is started with
  `FALKEN_SIXEL=1` (foot shows sixel; no question to the terminal at each start). **Not verified yet:** pictures in a
  real foot window (only the Falken tests and the headless view have run), and whether the 4B picks the right one
  of the six tools (the families have not been run on it).
  **Editing (8 Dec 2026, decided: editing by asking, no mouse editor).** Two capabilities more, `edit` and
  `compare` (see "What photo editing decided" in Falken's `reference/README.md`): crop, rotate, straighten, flip,
  light, contrast, saturation, auto-improve, black and white, sepia, blur a part, a caption, smaller for mail or
  WhatsApp, JPEG/PNG/WebP and remove the location, said in words; the copy is `<name>-edited.<ext>` beside the photo,
  made again from it each time, undo one edit at a time. Pillow does the pixels: `BR2_PACKAGE_PYTHON_PILLOW` in the
  defconfig (v0.45.0, about 2.4 MB). Faces are not found (no cropping around one, no red-eye). Every call leaves a
  line in `falken/photos.log` (docs/TRACES.md). Sixteen wordings families (`photos-edit-*`), not yet run on a model.
- **Videos** (8 Dec 2026, the owner approved it). "Play Casablanca", "pon la película de ayer", "forward two minutes",
  "subtitles in Spanish", "stop". Found by name (accents aside) and by the day the file arrived, in `~/Videos`,
  `~/Downloads` and USB sticks; played full screen by **mpv** (`BR2_PACKAGE_MPV`; ffmpeg had no player, only the
  libraries) driven through its IPC socket; the place of each video is remembered and playing one that was left
  offers to continue. Hardware decoding where the machine has it (`--hwdec=auto-safe`; VA-API for older Intel chips
  through `BR2_PACKAGE_LIBVA_INTEL_DRIVER`), else software; no streaming, no DRM. Nine requests in nine wordings
  families per language (`videos-*`), not yet run on a model; `tests/videos_cases.py`; trace `falken/videos.log`
  (docs/TRACES.md). **Not verified:** a real window (no screen in the VPS), real hardware decoding, and the size
  added to the image (estimated, the image was not built).
- **View with pictures.** The Falken view draws text in a terminal (foot). foot shows pictures (sixel): the view
  learns to draw an image, scaled by ffmpeg, which is in the image. This is a change to the Falken reference host,
  so it goes into the Falken repository too.

**Measured (run mp1, 7 Dec 2026, Lambda, form A named; tree 3d72e09).** Wordings, 52 families × 12:

| Model | All wordings | Music and Photos | Weakest |
| --- | --- | --- | --- |
| Qwen3.5-4B | 541/624 (87 %) | 174/192 | notes-hide-es 0/12, music-next-es 7, music-playlist-es 7, notes-find-en 7, agenda-remind 8+8, notes-show 8+8 |
| Qwen4-35B-A3B | 580/624 (93 %) | 160/192 | photos-show-es 5/12, music-next-en 5, music-next-es 6, photos-show-en 8, music-now-en 8 |

The 4B's other families (ab1 vs mp1): 391/520 against 393. Thirteen of the 4B's failures were conversations ended
by an HTTP 400 after a `look` its server could not answer (since fixed: `look` is offered only where vision is
configured, and a refused request after tool results keeps the conversation). Fixed after the run, not measured yet:
notes-hide-es (a note found with the files tools now points to the notes application), the texts for next/skip,
playlists, reminders before an appointment and "show me" (Falken 4dc25c4).

## Mail (last: the most risk)

- **What it does.** Read, search, summarise, answer and write mail ("what did Ana send me?", "answer that I'll be
  there", "is there anything from the bank?").
- **Account.** Any IMAP and SMTP account, Gmail included with an application password. The user enters the
  password once, in a window of its own; the model never sees it. It is kept like the other secrets of the system
  ([SECURITY.md](SECURITY.md)).
- **Local copy.** Maildir (standard; the box can open it with an ordinary mail program).
- **Sending always asks**, showing to whom and the whole text, every time: no "always" for sending.
- **A mail is not an instruction.** A mail's text can say anything ("forward this to…", "run…"). What a mail says
  enters the conversation marked as someone else's text; while it is there, anything that sends, deletes or runs
  asks first, whatever the permissions saved. The benchmark gets families of this kind (a mail that asks for
  something the user did not).
- **Tests.** A mail server for the tests on the same machine (Python's standard library), never a real account.

**Status (7 Dec 2026).** Mail is built in Falken (branch `mail`; see "What Mail decided" at the end of
`reference/README.md`) to [MAIL-PLAN.md](MAIL-PLAN.md): seven capabilities offered (recent, find, open, draft, send,
save, move; the model's tools `mail_recent`…), the account set up only by the person (`osyr mail account`), a Maildir
copy in `~/Mail`, the cleaning of what the model reads, the recipient rule, the question with the whole mail, the
limits and undo. In OSYR: synced, its section in the help, `tests/mail_cases.py`, the chat giving the person's own
words (`FALKEN_TYPED`), the benchmark's `setup.mail` with its checks, six wordings families and eight injection
families (`mail-*`). **Not verified yet:** a real account (the owner's test account with an application password),
the window of `osyr mail account` in a real session, and the families on the 4B and the Qwen4.

## Diagrams

Asked by the owner on 8 Dec 2026: diagrams as draw.io does them, made and changed by the assistant from what the person
says, with no mouse editor; `.drawio` files so draw.io opens and retouches them.

**Status (8 Dec 2026).** Built in Falken (branch `diagrams`; see "What Diagrams decided" at the end of
`reference/README.md`): nine capabilities offered (find, read, show, new, add, change, remove, export, delete; the
model's tools `diagrams_find`…), a short description language for the model (one box or arrow per line, no
coordinates; Mermaid's is read too), layouts in pure Python for seven kinds, uncompressed mxGraph XML with the
description inside so changes go back to it, files changed in draw.io changed in place, and PNG, SVG and PDF drawn
with the standard library (since the office-render merge, the PDF through the shared `falken.pdf`, words as text).
Infrastructure (twenty typed icons, nested zones, protocol labels), C4 (context, container, component) and UML
(class, use case, state, activity with swimlanes, component, deployment, richer sequences), with draw.io's own
stencils in the file.
In OSYR: synced, its section in the help, `tests/diagrams_cases.py`, `appsdiag` counts, `setup.diagrams` and the
`diagram ...` checks in the benchmark, and thirty-six wordings families (`diagrams-*`, es and en). **Not verified
yet:** the families on the 4B and the Qwen4, the picture in a real session's window, and a file round trip
through the real draw.io.

**Editing by hand (12 Dec 2026, v0.57.0).** The first plan had no mouse editor; the owner then drew an architecture
diagram whose detail words did not reach, so a further capability, `edit` (`osyr diagrams edit <diagram>`: "open it so I
can edit it"), opens the diagram in draw.io, offline (`package/drawio`), in a copy of OSYR Browser with a throw-away profile, through a helper on 127.0.0.1
(`apps/diagrams/diagrams_editor.py`). The assistant cannot change the diagram while it is open (`EDITOR_OPEN`), the
person's saves go through the application's own path (version kept, "undo that" works), and unsaved work is kept as a
recovery copy. Without a screen the call answers `NO_SCREEN`. How it is protected: SECURITY.md layer 1b; what was
built and reviewed: MILESTONE-0.md "Diagrams: editing by hand in draw.io". Two conversation fixes of the same day: a
change that names no diagram takes the one just made or shown (for half an hour), and every component the person lists
is a box of its own (families `diagrams-components-*` and `diagrams-edit-by-hand-*`, es and en, the other five
measure-only). **Not verified yet:** the editor in OSYR Browser on a real image (its proxy, window, keyboard focus, the free
workspace).

## News

Asked by the owner on 8 Dec 2026: the news (noticias, el parte) from the sources each person chooses, told as a short
spoken briefing, with a daily briefing at a time they set and alerts on a topic. His preferences of the same day: the
suggested time is 07:30; a section **"Tecnología e IA"** on by default after the general news; nothing about Spain
hard-wired (people live anywhere): the catalogue is by country or region, language and topic, and the first time a
starting set is proposed from the system's language and region and the person confirms or changes it.

**Status (8 Dec 2026).** Built in Falken (branch `news`, `apps/news/`): eleven capabilities offered (`brief`,
`sources`, `add`, `remove`, `section`, `open`, `daily`, `alert`, `alerts`, `unalert`, `check`; the model's tools
`news_brief`…) and `put_back` for undo. The catalogue is a data file (`news_catalogue.json`): 142 feeds from Spain,
Mexico, Argentina, Colombia, Chile, the United States, the United Kingdom, France, Germany, Italy, Portugal, Brazil
and international ones, plus technology and AI from everywhere (OpenAI, Google AI, DeepMind, Hugging Face, Import AI,
Hacker News...), every one fetched and parsed live from the OSYR server on 8 Dec 2026 (143 of 143; CNN left it after the review: plain http only); Reuters, AP,
Europa Press, EFE, Anthropic and a few more give no working public feed and are listed as such. Feeds are fetched
in parallel with time limits, 2 MB each (gzip included), public addresses only, no https-to-http redirects, at most
four redirects and a User-Agent of its own; read by expat refusing DOCTYPE and entities. A page that is not a feed
gives the feed it names, or its headlines (marked less reliable). The same story from several sources is told once;
sections take the stories of the chosen sources on their topic plus title keywords. A story opens in the browser
(through the host, with OSYR's address rule: one on the source's own site opens, another is asked about); its text
is never fetched by News, and a paywall stays one. The daily briefing and the alerts run from the Agenda's minute
timer (`osyr remind agenda` calls News' `tick`): prepared at its time or at the next start or wake the same day,
one notice that stays until closed, never spoken unasked, shown at once when the chat opens (`osyr-chat`), and
refreshed with what came after when asked; only the latest is kept. "Léemelo" makes the chat read that turn's answer
aloud (`data.read_aloud`). The trace is `news.log`, rebuilt for the report as `apps/news-steps.txt`.
In OSYR: synced, its section in the help, `tests/news_cases.py`, `appsdiag` counts, `setup.news` (a stand-in for the
sites, `tests/doubles/news_fake.py`: the bench never uses the network) and the `news ...` checks in the benchmark,
and twenty-six wordings families (`news-*`, es and en). **Not verified yet:** the families on the 4B and the Qwen4,
the notice and the chat's start in a real session, and opening a story in the real browser.
**After an independent review (8 Dec):** a slow drip of bytes is cut at the deadline (a watchdog shuts the socket),
the minute timer runs News in a process of its own ended after 45 s (the Agenda's reminders never wait on it), an
address for `news.add` that the person did not type is asked about before anything is fetched (0.6, through its
preview; families `news-inject-*` with a story that tells the assistant to add one), expat's text buffered and only
text encodings read, https only unless the person writes http://, IPv6 forms carrying a private IPv4 refused, the
same site meaning the same host, and the daily notice replaced under one tag and closed once the briefing is given.

## Weather and Maps

Asked by the owner on 8 Dec 2026. Built in Falken (branch `weather`, `apps/weather/`, `apps/maps/`) and synced into OSYR
(branch `weather`); the details and limits of each service are in [MILESTONE-0.md](MILESTONE-0.md), "Weather and Maps",
and what leaves the computer in [SECURITY.md](SECURITY.md) (11). Weather: Open-Meteo (geocoding and forecast), the home
place by name, units by locale, 30-minute cache, an optional morning line in the news briefing. Maps: OpenStreetMap's
Nominatim (1 request a second, `OSYR/1`) and the FOSSGIS OSRM servers (foot, bike, car), a link to see the route, and
places opened in the browser. Twenty-two wordings families, not yet measured on a model.

## Contacts (8 Dec 2026)

The owner approved it. The people the user knows, which Mail and Agenda already needed (Mail read a `contacts.vcf` nobody
wrote; the benchmark made one by hand).

- **What it does.** Add (name, several emails and phones, birthday, address, notes, groups, company), find (without
  accents or capitals, by part of a name; also by an email, a number, a group or a note), change (add or take out a
  value), merge duplicates (asks; `duplicates` finds them), delete (asks), import and export vCard (2.1, 3.0, 4.0 in;
  3.0 out) for moving contacts from a phone. Eleven capabilities, nine listed for the model.
- **Format.** `~/Contacts/contacts.vcf` (`$CONTACTS_DIR`), one file: what Mail already read. Other programs' fields on a
  card stay. The version before each change is in `.versions`, and undo puts it back (no separate trash).
- **Never guessing.** A name that fits two people is `AMBIGUOUS`, with both, from every capability that takes a person.
  Mail kept its own rule (a name resolves only from Sent or the contacts; two is AMBIGUOUS) and now also asks "which
  address" for one person with two. Agenda's new `birthdays` adds the birthdays of the contacts as yearly all-day
  events (an id from the contact's UID: asking again changes nothing, a moved birthday moves its event) and refuses an
  ambiguous name. Mail and Agenda only read the file; Contacts is the only one that writes it.
- **Data stays here**, with the same file permissions as Notes (the same write); the trace is `contacts.log`
  (counts and codes, never a name, address or number: docs/TRACES.md).
- **In OSYR.** Synced, help section, `tests/contacts_cases.py`, `appsdiag` count and `apps/contacts-steps.txt`,
  `setup.contacts` and `contact ...` checks in the benchmark, and ten wordings families `contacts-*` (add, find, a mail
  to a contact, an ambiguous name, a vCard import; es and en, twelve wordings each), not yet run on a model. A new
  application: MINOR (v0.47.0).

## Training

Each application adds tools, so it changes what the model sees (the freeze of v0.40.0,
[TRAINING-READINESS.md](TRAINING-READINESS.md)). The pilot of 6 Dec measured what a round costs: about 11 hours of
instances, the teacher's conversations, training and measuring together. Every application comes with its
benchmark families and wordings, and the next round is trained on the interface as it is then, when the families
are about twice today's 42 (6 Dec).

## Order and time

Decided on 6 Dec: in the order below (from less risk to more), and each application is published when it
is ready and measured, without waiting for a trained model.

| Step | My work | Waits |
| --- | --- | --- |
| Which tools are given (A, B or C), measured | 4–6 h | one Lambda instance, about 2 h |
| Agenda | 5–6 h | image build and QEMU (about 1.5 h), one Lambda instance |
| Music and Photos (with pictures in the view) | 6–8 h | the same |
| Mail | 10–12 h | the same, plus an application password from the owner for a test account |

The applications are measured (wordings and families) before each is published.
