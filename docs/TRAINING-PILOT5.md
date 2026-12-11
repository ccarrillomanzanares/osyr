# Training pilot 5: what changes from pilot 4

Pilot 4 did not pass its gate (+7.2 over the held-out kinds, +10 asked; news −17.8; docs/TRAINING-LOG.md, 11 Dec 2026).
Its conversations showed one main cause: under `OSYR_APP_TOOLS=named` the requests that name an application passed
36.7 % fine-tuned against the base's 52.9 % (the rest 57.6 against 45.3). Pilot 5 fixes it in the data (section 1) and
in the chat (section 2). Everything else (settings, phases, stop rules, masking of self-caused errors, the unchecked
service starts, the gate's stop signal) is as in docs/TRAINING-PILOT4.md.

## 1. Every turn trained with the tools of its own request

Under "named" the list of tools changes inside a conversation: when an application opens, its tools come in, its `use_`
tool goes, and its note joins the system text. `bench/sft_data.py` kept only the last request's list and system text,
and the trainer rendered every turn with them: a first `use_news` call was trained under a list that had the news tools
and no `use_news`. In pilot 4's mixture 2,665 of 5,932 conversations (45 %; 2,822 of 20,257 trained turns) taught a
call of a tool missing from the list it was rendered with (most often `use_mail`, `use_notes`, `use_news`,
`use_diagrams`). The model learned "with an application's tools listed, first open something".

- `bench/sft_data.py` now writes, for every assistant turn, the tools and system text of the logged request it answered
  (`turns`, `tool_lists`, `systems`): the request whose messages are exactly the ones before that turn; of several (the
  same variant sampled again), the latest at or before the conversation's last request, on the same slot first.
  On pilot 4's teacher runs every turn's request was found (0 missing of 5,062 conversations).
- `bench/pilot2_data.py --pilot5` (implies `--pilot4`; module `bench/pilot5_turns.py`):
  - a conversation with a turn whose request is not known is dropped; when a source (teacher or replay) loses more
    than `--max-unknown` (5 %) of its conversations so, the build stops (exit 3, nothing written): its request logs
    are missing, and a mixture of the other source alone would be built without anyone noticing;
  - a turn that calls a tool its own request did not list (a `use_` of an application already open, a made-up name)
    is masked: in the context, out of the loss (none in pilot 4's data once each turn has its own list);
  - each conversation is written as one record per run of consecutive turns answered under the same tools and system
    text: the messages up to that run's last turn, that request's system text and tools, and every earlier turn in
    `mask_turns` (context only). Each record is exactly a request the chat sent, so the trainer's `render()`
    (`pilot4_train.py`) needs no change;
  - **the hard check**: on the records as the trainer reads them, no turn in the loss may call a tool its record does
    not list. One that does stops the build (exit 4, `CHECK:` lines, no mixture written).
- `bench/pilot5_turns.py rebuild`: pilot 4's replay request logs were not copied back from the instance, so for the
  rebuild below its turns were rebuilt from the conversation (an application opens after the turn that called its
  `use_` tool or whose hint named one of its tools; one the request names by pilot 4's rule, or whose tool is called
  first, is open from the start, so a first `use_` of a named application is unlisted and masked) and the list of a
  logged teacher request with the same applications open (of those, the one with the longest descriptions: `fit()`
  shortens them when a turn does not fit); the system text is the conversation's own without the notes of the
  applications not open yet. Against the teacher's logged turns (`pilot5_turns.py compare`, whole lists with their
  descriptions and order) the rebuilt lists are the same in 5,055 of 5,062 conversations and the system texts in
  5,014 (the misses: an application the chat closed to make room, a memory block added during the conversation). In pilot 5 the mixture is
  built on the instance, where every request log is, and the rebuild is not used.

**Pilot 4's mixture rebuilt with the fix** (on the VPS, from the runs of `12110626`, the same settings):

| | pilot 4 | pilot 5 data path |
|---|---|---|
| conversations | 5,932 (4,859 teacher, 1,073 replay) | 5,918 (4,859 teacher, 1,059 replay: 14 replay without a rebuilt turn) |
| training records | 5,932 | 8,957 (2,688 conversations have more than one list) |
| trained turns | 20,257 | 20,151 |
| conversations teaching a call of an unlisted tool | 2,665 (45 %) | 0 |
| trained turns calling an unlisted tool | 2,822 | 0 (hard check passed) |
| records with the news tools listed: first trained call | `use_news` 316, a news tool 117 | `use_news` 0, a news tool 419 |
| text to train on (messages and tools) | 1.00 | 1.42 (the context before each list change is read again) |

The kinds, the teacher's coverage (237 of 294 training kinds with 3 or more conversations) and the gain estimate do not
change. Training takes about 40 % longer for the same mixture.

Tests: `tests/pilot5_cases.py`.

## 2. The chat (`agent/core.py`), under "named"

- **Applications named by a strict word list** (`_turn` and `fit()`): `apps_named` gets `APP_NAMED`: the
  applications' names and the words that mean nothing else, in the seven languages, with phrases that name nothing
  taken out (a screenshot, a video call). Without a list an application was named by its id and its id without the
  "s", so "Make a new presentation" opened news (`slides-new-en` 6 of 36), while Spanish "noticias" named nothing.
  The broader `APP_WORDS` of "fixed" is not used here: a named application's tools come first and `fit()` never
  closes it, and its words had false names ("cita de Einstein" the agenda, "He lied" music, "foto de pantalla"
  photos, "la carte du restaurant" maps, "un calcul" sheets, "el clima en la oficina" weather, "en la web" the
  browser). Now "new" names nothing; "noticias", "Nachrichten", "notizie", "actualités", "les nouvelles" name news;
  not "jornal" nor "infos" (a newspaper or some information is not always the News application).
- **`use_X` of an application already listed** answers `OPEN` with its tool names and says they were already listed and
  nothing was done yet (under "fixed", with the listing again): never an unknown tool.
- **App-hopping guard** (`hop_guard`): when three applications were opened with `use_` in one turn and none of their
  tools used, the next `use_` still opens what it names, but its hint names the ones opened unused and the application
  the request most likely belongs to (`likely_app`, the LIKELY_APP words): call its tools if they are listed, else open
  it. Once a turn (the guess comes from the request's words and does not change); traced as `hop`. Pilot 4's fine-tuned model opened notes, mail,
  diagrams, documents... until the request was too long for the server (233 of 7,212 held-out runs).
- **The open result says that nothing was done yet**: "Nothing was done yet: the tools of browser are listed for you
  now. Call the one the user's request needs to do it." (it was "The tools of browser are given to you now", which
  the 4B read as the browser being open: `browser-open-es` 0 of 36).

Tests: `chat_os_cases` in `tests/agent_cases.py`.

## 3. Bench families

`slides-new-named` (a new presentation, "new" in every wording; the presentation is made and the news untouched) and
`browser-open-named` (the browser named and an address to open; checked that it was opened and the site visited), in
es and en, and measure-only in fr, ca, de, it, pt (bench/wordings/README.md). An app-hopping family was not added:
`news-addsite` already measures that situation, and the bench cannot tell hopping from a legitimate look at several
applications; the guard is pinned in `tests/agent_cases.py`.

For the launch: `remote/pilot5.sh` (a copy of pilot 4's) passes `--pilot5` to `pilot2_data.py`; the new families of
section 3 need a split that places them (pilot 4's does not know them; `browser-open-named` is a close wording of `browser-samesite` and `browser-read`, so the draw keeps them on one side).
