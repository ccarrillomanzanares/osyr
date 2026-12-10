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

Not fixed here (open):
- German compounds ("Leuchtturmfoto", "Wirtschaftsnachrichten", "Strandfotos") do not name an application under
  "fixed": only whole words are matched. A suffix match for German would find them; not done, it needs its own
  traps.
- The other command-line questions of OSYR (`[y/N]` in `models`, `box`, `ai`, `translate`, `share`, `image`,
  `passwords`, `sync`) still take only the Spanish and English yes.
- `PROBE` and `TTS_PROBE` (the sentences that measure the speech speed) are Spanish or English; a French speaker's
  computer is measured with the English one.

## For the changelog of the next version

Not written into `changes.md` here: a heading `## v0.51.0 (unreleased)` there is read as the installed version
(`osyr version`, `tests/doc_cases.py`, `bench/verify.py installed_version`). To add when the version is cut:

- More of OSYR speaks French, Catalan, German, Italian and Portuguese, not only Spanish and English: what conversation mode says aloud ("One moment", "I'm listening", how to confirm, the notices of a slow computer and of the echo), the status line while the assistant reads and writes, the ringing notice of a call and its spoken "answer"/"hang up" words ("réponds", "abnehmen", "rispondi", "atende"...), the microphone and screen-reading messages, and the message when a task is given up.
- A question can be answered yes in every language: "oui", "o", "ja", "j", "sì" and "sim" now mean yes (they were taken as a no with words for the assistant), and "non", "nein" and "não" mean no.
- More words name an application in the five languages ("organigramme", "Flussdiagramm", "fluxograma", "actu", "Bilder", "Folien").
- The benchmark measures every model in all seven languages: 42 requests are also asked in French, Catalan, German, Italian and Portuguese, never used to train a model, and the report shows each language's change.

## Open questions for the owner

- Is the sample the right size, or should every request get its five languages (1,215 families more)?
- Should the gate of a training (pilot 2's rules) fail on a language that got worse, as it fails on an application?
  Today the report only names it.
- The families were written by the model that wrote the tooling and knew OSYR's commands; a native speaker's reading,
  or a second model blind to the commands, would make them fairer.
