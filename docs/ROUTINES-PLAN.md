# Routines: the assistant does a request by itself at set times

10 Dec 2026 · branch `routines` · code: `osyr/routine.py`, tests: `tests/routine_cases.py`

**The need.** "Every Monday at 9, summarise the news and my week's agenda"; "cada día a las 8 dime el tiempo y mis
citas"; "mañana a las 9 resúmeme las noticias". Until now a reminder (`osyr remind`) could only show a notice: the
assistant could not run a request at a set time, and asked for one it could claim it would.

## What was built

- `osyr routine add <when> <request> [--quiet]`, `list`, `last <id>`, `run-now <id> [--wait]`, `remove <id>`,
  `drafts`, `approve <draft>`, `discard <draft>`; JSON with `--json` as every command. Hidden: `fire <id> [--missed]`
  (the timer's), `restore` (at login, from sway's config, after `remind restore`).
- **When**, read in the seven languages of OSYR (es, en, fr, ca, de, it, pt):
  - every day, weekdays, weekends, days of the week and ranges ("mon,thu 18:30", "de lunes a viernes", "Mo-Fr 7:30",
    "du lundi au vendredi", "von Montag bis Freitag"), every day except some ("todos los días menos el domingo",
    "every day except saturday and sunday");
  - one time of day: "8:00", "a las 7 y media", "9 menos cuarto", "quarter to 9", "um halb 9", "tres quarts de 9",
    "9h moins le quart", "a las 12 de la noche" (00:00), "every evening at 9" (21:00), "cada mañana a las 8", the
    words for noon and midnight in every language, am/pm;
  - **one time only** (owner's decision, 10 Dec 2026): "tomorrow 9:00", "mañana a las 9", "demain à 9h", "morgen um
    9", "pasado mañana", "esta noche a las 10", "next monday at 9", "el lunes que viene", a date "2026-12-24 09:00".
    It removes itself after its run (its result stays in Notes); a time already gone is `ROUTINE_PAST`;
  - **never a guess**: what cannot be done or is not understood is `ROUTINE_UNSUPPORTED_SCHEDULE` with how to say it
    ("every 2 days", "every other day", "1st of every month", "every hour", two times in one routine, any word the
    parser does not know); no day at all is `ROUTINE_WHICH_DAY`, no time `ROUTINE_NO_TIME`.
  It is told back in plain words in the person's language ("cada lunes y jueves a las 09:00", "mañana a las 09:00").
- **Each routine is a user timer** made with `systemd-run` (`osyr-routine-<id>`, `OnCalendar`; a date for a
  one-off), as reminders are, recorded in `~/.local/share/osyr/routines.json`. That file and the drafts' are changed
  only under a lock (`routine.changing()`: read, change, write back), written to a temporary file of their own and
  put in place in one step: the chat, a run and the login can change them at once and no change is lost.
- **At login** (`restore`): a routine whose timer is gone (a restart) gets it again, and a time that fell while the
  computer was off (less than 24 h ago, after its last run, up to the very minute of the login) runs once, three
  minutes later, marked "missed while off". A routine whose timer is still there (sway started again, a second
  restore) is left alone: its timer ran what fell due. Each run records when it started (`fired`) and each queued
  missed run when it was queued (`queued`), so a missed run is never queued twice and is skipped when another run
  already covered its time. A one-off whose time went by more than 24 h ago is dropped.
- **A run** (`fire`): skipped on battery below 30 %; then a process of its own (the child, leader of its group):
  - it takes the lock that keeps runs one at a time (a `flock` in the runtime folder; waits up to 10 min, then is
    skipped and told) and holds it while it runs;
  - it looks at the battery again once it has the lock (the wait can be long);
  - it ends itself and everything it started after 15 minutes (`RUN_LIMIT`, its own alarm), and it ends with the
    process that waits for it (`PR_SET_PDEATHSIG`; the waiting process also ends the child's group on Ctrl+C or a
    stop): a chat's time limit or Ctrl+C on `run-now --wait` never leaves a run going on with no limit;
  - `routine remove` ends a run of that routine going on (the child records its process; the queued missed or
    run-now timer is stopped too);
  - lowest priority: the unit's `Nice=19`, `IOSchedulingClass=idle`, and `os.nice` in the run.
- **The model** is the one the chat would use: the active provider (`ai.provider()`), local or remote; with the
  local model, its second slot. Its name is recorded in the note, `routine list` and the trace.
- **The result** (owner's decision, 10 Dec 2026): saved in **Notes**, through the Notes application itself (`notes
  create`, then `notes add` at the top): one note per routine, "Rutina: <name>", the newest run first (when, the
  model, the answer, the drafts and what needs the person). A notice that stays until closed (the answer's start,
  how many drafts and "needs you", the note's title), spoken unless `--quiet`. `routine last <id>` prints the last
  run's section.
- **In the chat**: one line in the osyr tool's list (below). `routine list`, `last`, `drafts` and `run-now` run
  without a question; `add`, `remove` and `approve` answer `CONFIRM_REQUIRED` with their own question (when, in plain
  words, "once" for a one-off, the request, that it only reads and prepares changes as drafts; for `approve`, the
  draft whole), never "always". From a terminal they ask y/N.

## Safety (the central part)

- **What runs reads.** The run's tools are built from what each Falken application declares: capabilities with
  `falken/risk` = `read`, listed, with no `falken/view` (a window), no `falken/address` (a web address), no
  `falken/confirm` and no `falken/risk_by_preview`; not the browser; not the host's `undo` and `hide`; no
  `remember`, no `osyr` tool, no shell.
- **What would change something becomes a draft** (owner's decision, 10 Dec 2026). Capabilities of risk `create`,
  `modify` or `send` (a mail, an agenda entry, a note) are offered, but a call never runs: `Routine.run_command`
  keeps it (application, capability, arguments) as a draft and answers `DRAFTED`. At most 5 per run, 30 waiting in
  all, a week each. The person sees them in the note and the notice, lists them (`routine drafts`) and does one with
  `routine approve <draft>`: its question shows the call whole, and only then it runs, through the application as
  any command (the application's own confirmation is given by that same yes). Deleting and paying (risks `delete`,
  `spend`) are not offered and never become drafts: such steps are listed as "needs you" (`needs_you`).
- **A guard in code** on every call: anything not in the routine's set (also through `app_call`) is refused before
  it runs (`before_tool`, `ROUTINE_READ_ONLY`) and listed for the person.
- **What goes to the internet comes from the request.** The weather (`now`, `forecast`: `place`) and the maps
  (`lookup`: `query`; `route`: `origin`, `destination`) send their words to a service on the internet. In a run
  they take only places named in the routine's own request (or the weather's saved home); a place that came from a
  mail, a page or a note is refused and listed, so the run cannot carry what it read out to a third party.
- **Questions**: every question the agent would ask (a remote provider reading an application) is answered "no" by
  the headless UI and listed. A remote provider reads an application only with the person's saved "always"; one it
  was refused is not counted as run.
- **Outside text never makes, removes or approves anything.** The run has no tool that creates, changes or removes
  a routine. In the chat, `routine add`, `remove` and `approve` are refused (`ROUTINE_NOT_FROM_OUTSIDE`) in a turn
  that read outside content; and what a run wrote (`routine last`, `run-now --wait`, `drafts`) comes back marked as
  outside content, so the rest of that turn is tainted too (a later `routine add`, `remind add` or `memory add`).
  In a heard turn the command's own question is the safeguard.
- **Limits** (owner's decision, 10 Dec 2026: kept): 10 routines, 500 characters per request, 15 minutes per run, one
  at a time, 30 % battery, missed runs within 24 h.
- **Honest answers**: `routine add` tells the model (hint and `asks_a_change`, whole words and phrases of the seven
  languages: "cancel·la" is one word, "the text of" or "the posts" are not changes) when the request asks for a
  change, so it tells the person plainly that the routine will prepare it for them to approve, not do it; the
  bench's `routine-change-*` families check it, and `routine-decline-*` that a "no" is not reported as done.

## Traces

`tools.log`: every `osyr routine` command; each run as `routine run` (`start`, then `ok`, `fail`, `timeout` or
`skipped`, with its code, seconds and `model=... local=... tools=... needs=N drafts=N refused=N missed=0|1
once=0|1`; a missed run another run covered is `skipped ROUTINE_ALREADY_RAN`, a one-off gone by
`skipped ROUTINE_EXPIRED`); `routine approve` (ok or fail, with the application and capability); `routine note` when
Notes could not take the result. The run's agent writes its steps to `~/.local/state/osyr/routines.log` (provider,
timings, each tool and its code, `drafted`, `refused` with why, `stopped` with its code, errors, a crash's frames),
scrubbed like chat.log and sent whole by osyr-diag. Never the request, the answer or what a tool read.

## Measured

- Fixed prompt (the 4B's tokenizer, image's llama-server and template, `named`, with the shell): 4,758 tokens on
  main, 4,818 with the first routine line (+60); the line of this version is 24 tokens longer (`llama-tokenize` on
  the osyr tool): about 4,842 (+84 over main).
- `tests/routine_cases.py`: 201 cases. Each fix of the review of 10 Dec has cases that fail on the first version
  (commit debf53f) and pass now.

## Decisions

Owner's (10 Dec 2026, taken as recommended): results in Notes; a change is prepared as a draft approved later with
one confirmation; one-off requests allowed, removed after their run; the limits stay.
The implementer's: a missed time runs once if under 24 h; `run-now` runs in the background through a one-off timer
(`--wait` in the terminal); spoken by default, `--quiet` for a notice only; the chat refuses `routine add`, `remove`
and `approve` in a tainted turn instead of asking, except in a heard turn; a skipped one-off (battery) is removed
too, and the notice says it was not run.

## The changelog entry

`changes.md` is generated from `web/changelog.html`, whose first entry is read as the installed version, so the
entry goes in at release time:

> Routines: ask the assistant for something to be done again and again ("every Monday at 9, summarise the news and
> my week's agenda") or once ("tomorrow at 9, summarise the news"), and it does it by itself at that time. It asks
> first, saying when in plain words. The result goes to Notes and comes as a notice (said aloud too). A routine only
> reads: anything that would send, add or change something is prepared as a draft you approve later with one yes;
> deleting or paying is listed for you. Text the assistant reads (a mail, the news) can never create, change or
> approve anything. Same AI as the chat, lowest priority, never two at once, stops after 15 minutes, skipped on
> battery below 30 %; a time missed while the computer was off runs once when you log in. `osyr routine
> add|list|last|run-now|remove|drafts|approve`. In OSYR's seven languages.

## Not verified

A real model (4B or 35B) choosing `routine add` and writing a good summary unattended; real systemd timers and a
real login on the image (restore, missed runs, `PR_SET_PDEATHSIG` under systemd); the voice; the notice on a real
screen; the bench families on a model.
