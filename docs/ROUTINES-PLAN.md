# Routines: the assistant does a request by itself at set times

10 Dec 2026 · branch `routines` · code: `osyr/routine.py`, tests: `tests/routine_cases.py`

**The need.** "Every Monday at 9, summarise the news and my week's agenda"; "cada día a las 8 dime el tiempo y mis
citas". Until now a reminder (`osyr remind`) could only show a notice: the assistant could not run a request at a
set time, and asked for one it could claim it would.

## What was built

- `osyr routine add <when> <request> [--quiet]`, `list`, `last <id>`, `run-now <id> [--wait]`, `remove <id>`; JSON
  with `--json` as every command. Hidden: `fire <id> [--missed]` (the timer's), `restore` (at login, from sway's
  config, after `remind restore`).
- **When**: every day, weekdays, weekends, or days of the week, at a time. Read in the seven languages of OSYR (es,
  en, fr, ca, de, it, pt): "daily 8:00", "mon,thu 18:30", "cada lunes a las 9", "de lunes a viernes a las 7 y media",
  "tous les jours à 8h", "dilluns i dijous a les 9", "jeden Montag um 9 Uhr", "ogni giorno alle 8", "todas as
  segundas às 9", "every day at 7pm". A one-off ("tomorrow", "mañana a las 9", a date) is refused with
  `ROUTINE_ONCE` and pointed to `remind add`; "every week" with no day asks which (`ROUTINE_WHICH_DAY`). It is told
  back in plain words in the person's language ("cada lunes y jueves a las 09:00").
- **Each routine is a user timer** made with `systemd-run` (`osyr-routine-<id>`, `OnCalendar`), as reminders are,
  recorded in `~/.local/share/osyr/routines.json`. Transient timers do not outlive a restart, so `routine restore`
  at login makes them again, and a time that fell while the computer was off (less than 24 h ago, after the last
  run) runs once, three minutes after login, marked "missed while off" (as the Agenda's reminders).
- **A run** (`fire`): skipped on battery below 30 % (`power.on_ac`, `power.battery`), one at a time (a `flock` in
  the runtime folder; a run that finds another waits up to 10 min, then is skipped and told), at the lowest priority
  (the unit's `Nice=19`, `IOSchedulingClass=idle`, and `os.nice` in the run), in a process group of its own ended
  after 15 minutes (`RUN_LIMIT`). The process runs the assistant (`run_headless`) and prints its result; the parent
  writes the report, the notice and the trace.
- **The model** is the one the chat would use: the active provider (`ai.provider()`), local or remote; with the
  local model, its second slot (the chat's saved prompt stays in slot 0). The model's name is recorded in the
  report, `routine list` and the trace.
- **The result**: a notice that stays until closed, with the first 400 characters of the answer, how many things
  need the person, and where the report is; spoken too unless the routine was made `--quiet`; a Markdown report in
  `~/Documents/Routines/<name>/<date time>.md` (30 kept per routine); `routine last <id>` prints it.
- **In the chat**: one line in the osyr tool's list (+60 tokens, below). `routine list`, `last` and `run-now` run
  without a question; `add` and `remove` answer `CONFIRM_REQUIRED` with their own question (when, in plain words, the
  request, and that it only reads; a request that asks for a change says that part will not be done), never
  "always". From a terminal they ask y/N.

## Safety (the central part)

- **Read-only by construction.** The run's tools are built from what each Falken application declares: only
  capabilities with `falken/risk` = `read`, listed, with no `falken/view` (a window), no `falken/address` (a web
  address), no `falken/confirm` and no `falken/risk_by_preview`; the browser not at all (it opens pages and keeps
  tabs); the host's `undo` and `hide` removed; no `remember`, no `osyr` tool, no shell, no `look`. Today that is 35
  capabilities: agenda list/find, weather now/forecast/home, news brief/sources/alerts/check, mail recent/find/check,
  notes list/find/get, contacts, documents, sheets, slides, diagrams find/read, maps lookup/route, music/videos
  find/playing, photos find/albums.
- **A guard in code** as well: every application call goes through `Routine.run_command`, which refuses any
  capability not in that set (`ROUTINE_READ_ONLY`); any tool the run does not have (`mail_send`, `notes_create`,
  `osyr`) is refused before it runs (`before_tool`). Both are listed for the person as "needs you".
- **"Needs you"**: the model is told (in the routine's own short system prompt) to call `needs_you` for each step
  that would change something and to say it was not done; every question the agent would have asked (a remote
  provider reading an application, F.6) is answered "no" by the headless UI and listed the same way. A remote
  provider reads an application only when the person saved "always" for it in the chat.
- **Outside text never makes a routine.** The run has no tool that creates, changes or removes one. What the
  applications answer is marked as data (the core's `OUTSIDE_NOTE`), as in the chat. In the chat, `routine add` and
  `routine remove` are refused (`ROUTINE_NOT_FROM_OUTSIDE`) in a turn that read outside content; in a heard turn
  (talk mode starts tainted) the command's own question, which shows the schedule and the request, is the safeguard.
- **Limits**: 10 routines, 500 characters per request, 15 minutes per run, one at a time, 30 % battery.
- **Honest answers**: `routine add` tells the model (hint and `asks_a_change`) when the request asks for a change,
  so it tells the person plainly that the routine will only list it; the bench's `routine-change-*` families check
  it, and `routine-decline-*` that a "no" is not reported as done.

## Traces

`tools.log`: every `osyr routine` command, and each run as `routine run` (`start`, then `ok`, `fail`, `timeout` or
`skipped`, with its code, seconds and `model=... local=... tools=... needs=N refused=N missed=0|1`). The run's agent
writes its steps to `~/.local/state/osyr/routines.log` (provider, timings, each tool and its code, refused tools,
errors, a crash's frames), scrubbed like chat.log and sent whole by osyr-diag (SENT_LOGS). Never the request, the
answer or what a tool read. docs/TRACES.md has the rows.

## Measured

- Fixed prompt (the 4B's tokenizer and template, llama.cpp's `/apply-template` + `/tokenize`, image's
  llama-server in a bwrap, empty home, with the shell, `named`): 4,758 tokens on main, 4,818 with the routine line
  (+60). The routine's own run carries a smaller prompt: its system prompt and the `use_` tools of the 14
  applications it may read, plus `needs_you` (about 6,100 characters of tools).
- `tests/routine_cases.py`: 103 cases (when in seven languages, the commands with the timers double, the read-only
  tool set, a scripted model in this process and an OpenAI-compatible scripted server for the run in its own
  process: battery, lock, time limit, model down, run-now, restore and missed runs, injection through a note, a
  remote provider not allowed, the chat's refusal in a tainted turn).

## Decisions taken (by the implementer; the owner may change them)

1. Reports in `~/Documents/Routines/` as Markdown files, not in Notes: they are the routine's output, not the
   person's notes, and a Notes note would be listed among theirs. The assistant reads them with `files_read` or
   `routine last`.
2. A missed time runs once if it was less than 24 h ago; older ones are dropped (a Monday summary on Thursday is
   of little use).
3. `run-now` runs in the background through a one-off timer (the person gets the notice); `--wait` runs it in the
   terminal.
4. Spoken by default, like reminders; `--quiet` for a notice only. OSYR has no "spoken notices" setting yet.
5. The chat refuses `routine add/remove` in a tainted turn instead of asking, except in a heard turn.

## Open questions for the owner

- Limits: 10 routines, 15 minutes, 30 % battery, 24 h for missed runs: right numbers?
- Should a routine be able to *prepare* a change for one tap (a mail draft, an agenda entry to confirm) instead of
  only listing it?
- Reports in Documents/Routines or in Notes?
- One-off scheduled requests ("tomorrow at 9, summarise the news"): today refused; worth adding?
- The changelog entry: `changes.md` is generated from `web/changelog.html`, and its first entry is read as the
  installed version (`osyr doc changes`, tests/doc_cases.py and version_cases.py fail with an "unreleased" block),
  so the entry is written here and goes in at release time:
  > Routines: ask the assistant for something to be done again and again ("every Monday at 9, summarise the news
  > and my week's agenda") and it does it by itself at that time, leaving the result as a notice (said aloud too)
  > and a report in Documents/Routines. It asks first, saying when in plain words. A routine only reads: it never
  > sends, deletes, adds or buys anything; such steps are listed for you as "Needs you". Text the assistant reads
  > (a mail, the news) can never create or change a routine. Same AI as the chat, lowest priority, never two at
  > once, stops after 15 minutes, skipped on battery below 30 %; a time missed while the computer was off runs once
  > when you log in. `osyr routine add|list|last|run-now|remove`. In OSYR's seven languages.

## Not verified

A real model (4B or 35B) choosing `routine add` and writing a good summary unattended; real systemd timers and a
real login on the image (restore, missed runs); the voice; the notice on a real screen; the bench families on a
model. None needs the image to be rebuilt to try, except the sway line.
