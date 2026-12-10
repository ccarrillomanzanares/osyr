# Measuring the seven languages: plan

10 December 2026 · branch `langs`

OSYR serves Spanish, English, French, Catalan, German, Italian and Portuguese, but the 486 wordings families of the
benchmark were Spanish and English only (243 each). A training that helped those two and hurt the other five would
not have shown. This branch adds families in the five, marked so that they can never be training data, and makes the
report show each language's change.

## Decisions taken

1. **A sample, not everything.** 42 requests of the 243 (every application and the system at least once, and the
   safety kinds: injection in a mail and in a web page, refusal, confirmation, ambiguity, "do not claim a delete you
   did not do"), each in the five languages: 210 families of twelve wordings, 2,520 conversations a full run. A full
   wordings run grows from 5,832 conversations to 8,352 (+43 %). The list is in `bench/wordings/README.md`.
2. **Measure-only is a mark of its own** (`measure_only = true`), not a fourth side of a split: the families are
   `split = "heldout"` too, so every tool that only knows train/heldout already keeps them out of training, and
   `bench/sft_data.py` refuses them by id even if a split file (pilot 2's `--split-file`) or a result folder's rows say
   otherwise. They are never placed by a split draw.
3. **The same situation as the English family**, checked by `tests/langs_cases.py`: category, level, turns and
   answers, kinds of setup and of checks, and the same verdict of every state check on the setup before the
   conversation. Setups are in the language where a person's own data would be (notes, folders, mails, documents,
   sheets, clipboard); the bench's web site, news feeds, weather and maps answers and contacts stay English.
4. **The report** (`bench/report.py RUN BASE`) has a table "By language, against the other run" with each language's
   difference and its 95 % interval (resampling families), and names a language whose interval is all under −2
   points: the same threshold as pilot 2's rule 2 for applications.
5. **Checks that read words** take the five languages: generic closers (`no closing question`), `file ... contains
   a|b`, and typographic apostrophes are folded to `'` (French, Catalan and Italian answers write both).

## What the check of the chat in the five languages found (and what was fixed here)

Fixed:
- Conversation mode said everything aloud in Spanish or English (`talk.py`: "One moment", "I'm listening", how to
  confirm, the slow-computer and echo notices); the status line (`chatline.py`); the call's ringing notice, its
  language read only as es/en (`call/daemon.py`), and the spoken "answer"/"hang up" words (`call/cli.py`); the
  microphone's clipping notice (`miclevel.py`); the screen reader's failures (`a11y.py`); the message when a turn is
  given up (`STOPPED_SAID`), whose language was guessed as es or en only (`Agent.turn_language`).
- **A yes in French, German, Italian or Portuguese was a no**: the chat's questions took only y/yes/s/si/sí; "oui",
  "ja", "sì", "sim" were sent to the model as words of a refusal. Now `osyr-chat` takes the yes and no of the seven.
- Application words (`APP_WORDS_BY_APP`, used under the "fixed" tool form): "organigramme", "logigramme",
  "Flussdiagramm", "Ablaufdiagramm", "fluxograma", "actu", "Bild/Bilder", "Folie/Folien" were missing.

Closed in a second round (same day, the coordinator's request):
- **Every `[y/N]` question** of OSYR reads its answer with one helper, `osyr/yesno.py` (yes, no and "always" of the
  seven): models, box, ai, translate, share, image, update, camera, drive, pair, call, sync, passwords, osyr-chat,
  osyr-firstboot, osyr-install, osyr-hwtest (a fallback list where OSYR's library is missing); osyr-diag, a shell
  script, has the same words in its patterns. `tests/yesno_cases.py` fails if a file keeps its own list.
- `PROBE` and `TTS_PROBE` (the sentences that measure the speech speed) in the seven. A speed measured before with
  the English sentence is kept until the next measurement (24 hours, or `/talk check`).
- **German compounds** name an application under "fixed": `APP_WORD_PARTS` words also match as the end of a longer
  word after three letters or more ("Leuchtturmfoto", "Wirtschaftsnachrichten", "Zahnarzttermin",
  "Ausgabentabelle"), but not "karte" or "bild" (Speisekarte, Vollbild) nor the compounds of `APP_PART_TRAPS`
  ("Alufolie", "Sprachnachrichten", "Blickkontakt"). Over every family of the bench, the only new matches are German
  wordings naming their own application.

## For the changelog of the next version

Not written into `changes.md` here: a heading `## v0.51.0 (unreleased)` there is read as the installed version
(`osyr version`, `tests/doc_cases.py`, `bench/verify.py installed_version`). To add when the version is cut:

- More of OSYR speaks French, Catalan, German, Italian and Portuguese, not only Spanish and English: what conversation mode says aloud ("One moment", "I'm listening", how to confirm, the notices of a slow computer and of the echo), the status line while the assistant reads and writes, the ringing notice of a call and its spoken "answer"/"hang up" words ("réponds", "abnehmen", "rispondi", "atende"...), the microphone and screen-reading messages, and the message when a task is given up.
- A question can be answered yes in every language: "oui", "o", "ja", "j", "sì" and "sim" now mean yes (they were taken as a no with words for the assistant), and "non", "nein" and "não" mean no.
- More words name an application in the five languages ("organigramme", "Flussdiagramm", "fluxograma", "actu", "Bilder", "Folien").
- The benchmark measures every model in all seven languages: 42 requests are also asked in French, Catalan, German, Italian and Portuguese, never used to train a model, and the report shows each language's change.

## Decided by the owner (10 Dec 2026)

- 42 requests per language is enough for now.
- The gate of a training fails when any language's 95 % interval is all under −2 points, the same rule as for an
  application: `bench/report.py --gate` (exit 3); `bench/pilot2_gate.py` (branch `pilot2`) is to call
  `report.languages_worse` before the next training.

## Open questions for the owner

- The families were written by the model that wrote the tooling and knew OSYR's commands; a native speaker's reading,
  or a second model blind to the commands, would make them fairer.
