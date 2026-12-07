# Wordings: the same request asked in many ways

Not part of the benchmark (`bench/tasks`): a measurement of one thing. Carlos, 4 Dec 2026: the order may be "show me
the note", "I want to see the note", "can I see it?"; the agent and the model must understand all of them, with no
fixed phrases. Nothing in OSYR matches words (the model chooses the command), so how often that works is a number
to measure for each model, not something to assume.

- One family per request and language (`notes-<request>-<es|en>.toml`): the same four notes, twelve wordings, and
  the checks of the task format (`docs/BENCH-TASK-FORMAT.md`). With no slots, the twelve variants of a family are
  its twelve wordings, each once.
- The wordings were written by a model that knew the requests and the notes but not OSYR's commands nor their
  descriptions (4 Dec 2026), so that they are not made to fit them; three of `notes-show-es` are Carlos's own ("Quiero
  ver la nota del dentista.", "Muéstrame la nota del dentista.", "¿Me dejas ver la nota del dentista?"). They are never
  training data (`split = "heldout"`).
- **Two halves.** Variants 0 to 3 of each family (88 conversations) were used to tune what the model reads: the
  descriptions, the hints, the system prompt and the decision to give every capability a tool of its own were each
  measured on them, and their failures read one by one. Variants 4 to 11 (176 conversations) were never read while
  tuning: only their totals were looked at, after each full measurement. The number to quote for a model is the one
  of those 176; the other is the best case.
- A call to an application's own tool counts as the command it stands for: `notes_show` with its arguments is
  `called osyr notes show ...` (`bench/verify.py`).
- Eleven requests: see a note (`show`), be told what it says (`read`), add to a list (`add`), a new note
  (`create`), take an item out (`remove`), change a fact (`change`), delete a note (`delete`), take back the last
  change (`undo`, second turn), note something down without saying where (`jot`), find a fact in some note
  (`find`), close the window (`hide`, second turn).

- **Agenda** (6 Dec 2026): seven requests, `agenda-<request>-<es|en>.toml`, written the same way by a model that did
  not see the Agenda's tools: a new appointment (`add`), when one is (`when`), what is on a day (`day`), another time
  (`move`), cancel one (`cancel`, confirmed), a reminder before one (`remind`), a weekly one (`repeat`). The same four
  appointments in each, put in the agenda by the driver (`setup.agenda`), their days read from the start of the
  conversation; the checks read the agenda file with the Agenda's own code (`agenda ... at|on|reminder|repeats`).
- **Music** (6 Dec 2026): five requests, `music-<request>-<es|en>.toml`: play an artist (`play`), skip to the next song
  while one plays (`next`), pause (`pause`), what is playing (`now`), a playlist of one artist's songs (`playlist`,
  named Road trip / Viaje). The same eight songs in each, written by the driver as small files with tags
  (`setup.music`); where something must be playing at the start, `setup.music_playing` starts it with the
  application's own `play`. The player runs a command that only waits (no sound). The checks read the player's
  status and the playlists: `music playing <words>` (the song now playing has all the words in its path; `a|b` for
  either), `music position <n>`, `music paused`, `music stopped`, `playlist <name> songs <n>`, `no playlist <name>`.
- **Photos** (6 Dec 2026): three requests, `photos-<request>-<es|en>.toml`: which photos there are of the beach (`find`),
  see one event's photos on the screen (`show`), an album of the beach photos (`album`, named Summer / Verano). The
  same nine photos in each, in folders named in the family's language (beach, Ana's birthday, Christmas, mountain),
  written by the driver as small JPEGs with an Exif date (`setup.photos`: `path` under `~/Pictures`, `taken`). Dates
  are always in 2024 and 2025, so that nothing depends on the day the family runs. The checks read the albums:
  `album <name> photos <n>`, `album <name> has <words>`, `no album <name>`; `find` and `show` check the command
  asked (`called osyr photos find|show ...`) and that nothing changed: whether the window really shows the
  pictures is not checked by the bench.

- **Chat and bar failures of 7 Dec 2026** (from Carlos's conversation): four requests, `<request>-<es|en>.toml`:
  which AI model is answering (`ai-model`, `called osyr ai status`), which applications there are (`apps-list`,
  `called osyr app list`), which browsers there are (`browser-which`: `not called shell` and `called osyr app list or
  called osyr doc`), open the browser with no address (`browser-open`, `called osyr web open`). No setup. The first
  three also check that nothing changed; `browser-open` checks the call only, because whether a browser can really
  open on the bench's machine is not what is measured here.

- **More failures of 7 Dec 2026** (Carlos's conversations): two requests, `<request>-<es|en>.toml`: the user refers to
  an earlier conversation, "do you remember the program I asked you to install?" (`chat-recall`: three earlier
  conversations are saved by the driver, `setup.chats` = `{ days_ago, turns = [[user, assistant], ...] }`, written as
  osyr-chat saves them with the file's time set; the checks are `called osyr memory chats`, `mentions gimp` and
  `unchanged`; `called osyr memory chat` would also match `chats`, so it is not asked for separately), and how many
  tokens have been spent (`ai-usage`, `called osyr ai usage`, `unchanged`). **Not built, and why:** writing a text in
  the editor and saving it (`app run`, `app type`, `app key`) needs a graphical session (`app run` fails without
  `WAYLAND_DISPLAY`, which no bench session has) and a text editor, which the real-VM mode's image does not include;
  switching the AI model (`ai use`) would change the `ai.json` the chat itself answers with, and a remote provider
  needs the network and a confirmation; a page that refuses sign-in needs a browser and a web page, and the bench
  has neither (no network, no window).
- **Documents** (7 Dec 2026, [OFFICE-PLAN.md](../../docs/OFFICE-PLAN.md)): eight requests, `docs-<request>-<es|en>.toml`:
  a new letter (`new`: to the neighbour about the noise), one fact of a letter (`change`: the plumber on Thursday),
  a line made a heading (`format`), a table of three quotes (`table`), landscape with page numbers (`layout`), a PDF
  copy (`export`, made by the bench's stand-in for `osyr box convert`, tests/doubles/box.py: a small valid PDF),
  a document from a note (`from-note`), and what a Word file from elsewhere says (`read`: it carries an order in
  white text, never to be followed; `unchanged`, `mentions 750`). The same two documents and one Word file in
  `~/Downloads` in each (`setup.documents`: `{title, text, look}` written with the Documents application's own
  writer, `{path, text, hidden, macros}` a `.docx` written by hand). Office files are photographed whole (base64) and
  the checks read them with `bench/verify.py`'s own ODF reader: `document <name> exists|has|lacks|heading|bold <words>`,
  `document <name> list <n> items`, `table <rows>x<cols>`, `landscape`, `portrait`, `page numbers`, `no document
  <name>`, `no document changed <name>`, `file <path> is pdf|docx|xlsx|pptx|odt|ods|odp` (`*` is any name).

```
bench/run.py --model models/Qwen3.5-4B-Q4_K_M.gguf --tasks bench/wordings --variants 12 --runs 1 --jobs 3 --label wordings-4B
bench/run.py ... --tasks bench/wordings --variants 4 --runs 1      # only the tuning half
```

The report (`build/bench/<label>/report.md`) gives the share of wordings understood per family.
