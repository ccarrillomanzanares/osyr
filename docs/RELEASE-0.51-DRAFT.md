# v0.51.0 — draft of the changelog entry

Collected at the v0.51 merge (10 Dec 2026) from each branch's plan. Not in `changes.md` or `web/changelog.html` yet:
their first entry is read as the installed version (`osyr version`, `tests/doc_cases.py`, `bench/verify.py
installed_version`), so the entry goes in when the version is cut. Version: MINOR (new commands: `osyr pdf form`,
`osyr sys diagnose|fix`, `osyr routine`, `osyr meeting`, `osyr files search|index`).

Sources: `docs/BENCH-LANGUAGES-PLAN.md` (langs), `docs/PDFFORMS-PLAN.md`, `docs/SLOWPC-PLAN.md`,
`docs/ROUTINES-PLAN.md`, `docs/MEETINGS-PLAN.md`, `docs/DOCSEARCH-PLAN.md`.

## Seven languages (branch `langs`)

- More of OSYR speaks French, Catalan, German, Italian and Portuguese, not only Spanish and English: what conversation
  mode says aloud ("One moment", "I'm listening", how to confirm, the notices of a slow computer and of the echo), the
  status line while the assistant reads and writes, the ringing notice of a call and its spoken "answer"/"hang up"
  words ("réponds", "abnehmen", "rispondi", "atende"...), the microphone and screen-reading messages, and the message
  when a task is given up.
- A question can be answered yes in every language: "oui", "o", "ja", "j", "sì" and "sim" now mean yes (they were
  taken as a no with words for the assistant), and "non", "nein" and "não" mean no.
- More words name an application in the five languages ("organigramme", "Flussdiagramm", "fluxograma", "actu",
  "Bilder", "Folien").
- The benchmark measures every model in all seven languages: 42 requests are also asked in French, Catalan, German,
  Italian and Portuguese, never used to train a model, and the report shows each language's change.

## PDF forms (branch `pdfforms`)

- The assistant fills in PDF forms (an application from the town hall, a tax form): it reads the form's boxes,
  proposes what it knows from the conversation, your memory and your contacts, asks for everything else (never
  guessing an ID number, an IBAN or a date other than today's), shows every value before saving and saves a new file
  beside the original (`<name>-filled.pdf`, the ending in your language). It never signs or sends. Flat or scanned
  PDFs and XFA-only forms are said plainly not to be fillable. Scripts and links that would open or send something are
  left out of the copy. New commands `osyr pdf form fields` and `osyr pdf form fill`.

## Why is my laptop slow? (branch `slowpc`)

- Why is my laptop slow? Tell the assistant, or run `osyr sys diagnose`: it shows the likely causes and proposes
  fixes (`osyr sys fix`), each asked first and undone with `osyr sys fix undo`.

## Routines (branch `routines`)

- Routines: ask the assistant for something to be done again and again ("every Monday at 9, summarise the news and my
  week's agenda") or once ("tomorrow at 9, summarise the news"), and it does it by itself at that time. It asks first,
  saying when in plain words. The result goes to Notes and comes as a notice (said aloud too). A routine only reads:
  anything that would send, add or change something is prepared as a draft you approve later with one yes; deleting
  or paying is listed for you. Text the assistant reads (a mail, the news) can never create, change or approve
  anything. Same AI as the chat, lowest priority, never two at once, stops after 15 minutes, skipped on battery below
  30 %; a time missed while the computer was off runs once when you log in. `osyr routine
  add|list|last|run-now|remove|drafts|approve`. In OSYR's seven languages.

## Meeting and call notes (branch `meetnotes`)

- Notes from a meeting or a call: press Super+Alt+M (or ask the assistant, which asks first) to record a meeting with
  the microphone; a red band and a red notice show while it records. Afterwards, in the background and at the lowest
  priority, OSYR writes down what was said with this computer's speech recognition (in pieces, resumable, with
  progress: `osyr meeting status`), and the assistant's model summarises it in pieces into a note in Notes: a summary,
  the decisions and the action items, in the meeting's language (any of OSYR's seven). The action items can go into
  the agenda, always after a question with the exact list (`osyr meeting agenda`). The recording (Opus, about 11 MB an
  hour) and the transcript are in `~/Recordings`, and stay on this computer; with a remote AI provider the transcript
  is sent for the summary only after a yes. A call is recorded only when asked for, after a question, and OSYR says
  aloud that the call is being recorded. Deleting the meeting's note offers to delete its recording; `osyr meeting
  delete` deletes it. Help: "Meeting and call notes", with a note on recording other people.

## Document search (branch `docsearch`)

- Find a document by what it says, not only by its name: "the insurance PDF they sent me in summer", "la factura de
  la luz de octubre". `osyr files search` (and the assistant) looks in an index of your documents (Documents,
  Downloads, Desktop, Notes: PDF, LibreOffice, Word, Excel, PowerPoint and text) by their words and their meaning,
  in several languages, and shows the passage that matched. The index is built in the background only while the
  computer is plugged in and free, at the lowest priority; `osyr files index` shows it and pauses, resumes,
  rebuilds or deletes it. It stays on the computer, readable only by you; keys, passwords and hidden folders are
  never indexed. When nothing has the words in its name, `osyr files find` now also looks in the index. The image
  adds a small model for meaning (about 115 MB).

## Build notes

- Document search needs SQLite with FTS5: `external.mk` adds `SQLITE_CFLAGS += -DSQLITE_ENABLE_FTS5` (Buildroot
  offers FTS3 only; the change is in `external.mk`, not in the defconfig). A build tree made before it needs
  `make sqlite-dirclean` before the image build, or libsqlite3 stays without FTS5.
- `scripts/download-model.sh` fetches the embedding model (granite-embedding-107m-multilingual Q8_0, about 115 MiB,
  into `models/embed`); `post-build.sh` copies it to `/usr/share/osyr/models/embed`. Run it before the build.

## Notes for whoever cuts the release

- The fixed prompt grows by 208 tokens over v0.50 (Qwen3.5-4B tokenizer, `llama-tokenize`, system text plus the
  tools' JSON in the `named` form with the shell, without the chat template: 4,567 → 4,775; the system text is
  unchanged at 1,009, the tools go from 3,558 to 3,766, all of it in the `osyr` tool, 1,000 → 1,198). Not yet
  measured with a model.
- The measure-only families of pdfforms, slowpc, routines and docsearch got the `measure_only = true` mark at the
  merge (they had a comment), and slowpc's and routines' twelve wordings each (they had six).
