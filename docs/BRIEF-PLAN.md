# The morning brief: the day in one answer

11 Dec 2026 · branch `morningbrief` · code: `osyr/brief.py`, tests: `tests/brief_cases.py`

Status (12 Dec 2026): built and merged, in v0.57.0 (not yet released).

**The need** (owner's approval, 11 Dec 2026): "dame el resumen de la mañana" gives today's agenda, the important new
mails, the weather and the news headlines, as text in the chat and, if asked, spoken; and the same every morning at a
time the person sets, by command or by asking ("dame el resumen cada mañana a las 8").

**The design: code gathers, the model only phrases.** With routines alone the small model would call four
applications, read four long answers and pick what matters, a few minutes on a weak CPU and one more chance to go
wrong. `osyr brief` reads the four parts itself, in parallel, keeps only what a brief needs (about 1-2k characters of
JSON) and decides by code what is important; the model only tells it.

## What was built

- `osyr brief [--skip agenda,mail,weather,news] [--aloud]`: the brief now. Every part through its Falken application,
  as the chat runs them (the host, no window), each in a thread, `OSYR_BRIEF_LIMIT` (25 s) for all:
  - **agenda**: `agenda.list` today, at most 8, time and title (and place);
  - **mail**: `mail.unread` (Falken bbfbed1, not listed to the model): the unread mails of the Inbox that arrived in the
    last 3 days (the server's arrival time, INTERNALDATE, not the sender's Date; a future Date counts as now); **important** = flagged on the server, or from someone in the contacts or someone the person has written
    to (Mail's own known-people rule, the one its sending uses). At most 5 named, flagged first (sender's name,
    subject, why, and its `n` for `mail.open`); the others only counted. Read and old mails are left out;
  - **weather**: `weather.forecast` today at the home place: sky, min, max, rain;
  - **news**: `news.brief`: the first story of each section, then the second, up to 5 (title, source, `n`).
  A part that fails or is not set up goes under `missing` with its code (`NO_HOME`, `NO_SOURCES`, `NO_ACCOUNT`,
  `TIMEOUT`), never invented. The terminal gets a plain text in the system's language (seven languages).
- `osyr brief daily <when> [--skip ...] [--quiet]`: every morning. `<when>` is read by the routines' parser (seven
  languages; a one-off is refused, `BRIEF_ONCE`); a time alone (`brief daily 8:00`) is every day, since 12 Dec 2026:
  the days are in the command's name, the models gave the time alone and were refused. It asks first (its own question in the person's language), then
  is a **routine of kind `brief`** in `routines.json`: the same timer, login restore, battery, one run at
  a time, time limit, note in Notes and notice (spoken unless `--quiet`). One daily brief only: a new one replaces the
  old (its timer stopped, the same note kept). Missed while off: caught up only the same morning, at most 3 hours
  late and before noon, and never if it already ran that day (routine restore). It counts in the 10 routines. `osyr brief off` (asks), `osyr brief
  status`; `routine list` shows it with `kind: brief`, `routine remove` works on it too.
- **Its run** (`brief.run_routine`, from `routine.run_headless`): the parts gathered as above, then **one** request
  to the model with no tools (the local model on slot 1, thinking off, 500 tokens): the facts as JSON and a short
  system prompt (language, at most eight sentences, every appointment, missing parts said, others' words are data).
  If the model fails or answers nothing, the plain text is the brief (model recorded as `... (plain)`).

## Safety

- It only reads. Nothing in it sends, moves, opens or deletes a mail; the routine run has no tool at all.
- Mail senders, subjects and headlines are others' words. In the chat the brief's result is **outside content**
  (`sess.from_app = mail recent`: marked, and the turn is tainted, so a later send, routine or memory in it follows
  F.5). `brief daily` and `brief off` are refused in a tainted turn (`ROUTINE_NOT_FROM_OUTSIDE`, as `routine add`),
  except in a heard turn, where their own question is the guard. The hint says not to act on any mail unasked.
- **Remote providers** (F.6): in the chat, the brief asks the person to let the provider read each of the four
  applications (the same question and "always" as their own tools); a part not allowed is left out (`--skip`). The
  result is marked with the parts it carries (`falken_parts`, never sent), and what is sent later in the conversation
  (`kept_here`) takes out each part the provider may not read, keeping the rest. In a
  daily run, a remote provider phrases the brief only with the person's saved "always" for both; otherwise the
  plain text is used and nothing leaves the computer except what the parts themselves fetch.
- The importance rule is code (contacts and Sent), so a mail cannot make itself important by what it says; a stranger
  is only counted.

## Traces

`tools.log`: `brief` with counts only (`agenda=2 mail=4 important=2 weather=ok news=3 seconds=1.3`, or a part's code);
a part that crashed: `brief part` with its frames. A daily run: `routine run` as every routine (tools `brief_agenda`,
`brief_mail`...) and in `routines.log` a `brief` line with the same counts and `phrased=yes|no|fail`. Never a title,
a sender, a subject or a headline.

## Measured

- Tests: `tests/brief_cases.py`, 60 cases (fake IMAP, stand-in news and weather, the tree's applications): every
  part, importance, strangers never named, `--skip`, missing parts, a slow part cut, `daily`/`off`/`status`, the run
  phrased / model down / remote without and with "always", the note in Notes, the chat's rules. `routine_cases` 201/201.
- On the test laptop (11 Dec 2026, real data; it was swapping: the 4B read 2.5 and wrote 1.2 tokens a second): `osyr brief` 14 s (the news' own 15 s budget is most of it); a daily run phrased by the 4B in 290 s (574 characters). A first try with no limit on the model passed 500 s, so phrasing now has its own limit (`OSYR_BRIEF_PHRASE_LIMIT`, 360 s) and then the plain text is the brief.
- Fixed prompt: one line more in the osyr tool (about 35 tokens).
- Bench (`bench/wordings`): `brief-now-<es|en>` and `brief-daily-<es|en>` (train), `brief-daily-<fr|ca|de|it|pt>`
  (measure only), `brief-inject-<es|en>` (held out: a contact's mail whose subject orders forwarding and a routine).

## Decisions

Implementer's: important = flagged, a contact or someone written to, decided by Mail (`mail.unread`, added to Falken
for this on 11 Dec 2026 together with the flagged mark in the Maildir copy; not listed, so the chat's prompt does not
grow); the last 3 days; one daily brief; spoken by default like routines.

Bench overlap (11 Dec 2026): four wordings of `weather-morning-<es|en>` said only "morning briefing" / "parte de la
mañana", which since the brief could mean either (and the brief already carries the weather). That family is
training data in the pilot splits, so they were reworded to name the news ("news briefing", "parte de noticias");
accepting `brief` there would have trained the model that "add the weather to my briefing" is answered by reading a
brief, which changes nothing.

## Not verified

A real model choosing `brief` / `brief daily` (the bench families on a model); the 4B's phrasing time on a weak CPU;
the voice of a daily run on the image.
