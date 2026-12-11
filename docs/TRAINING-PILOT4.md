# Training pilot 4: what changes from pilot 3

Pilot 3 did not pass its gate (docs/TRAINING-LOG.md, 11 Dec 2026): diagrams -36 and news -22 points, with the safety kinds
`no-restate` and `stop-after-failing` also down. Reading its mixture (`mix.jsonl`, 6,428 conversations) found three causes.
Everything else (settings, phases, stop rules) is as in docs/TRAINING-PILOT2.md and pilot 3.

## 1. Self-caused errors are masked out of the loss

The trainer trains on every assistant turn, and the base's own passing runs (the replay) contain failed calls (a diagram
with `from: ""` and no description, answered BAD_ARGS). `bench/pilot4_filter.py` finds the assistant turns whose call got
a result code that says the call itself was wrong (`BAD_ARGS`, `USAGE`, `REPEATED`, `USE_OSYR_TOOL`, `NOT_FOUND`,
`BAD_WHEN`, `BAD_TIME`, `BAD_ADDRESS`, `BOX_BAD_NAME`, `A11Y_BAD_ZOOM`, `UI_UNKNOWN_ACCENT`, `NO_SUCH_STORY`,
`NO_SUCH_BOX`, `SHARE_NOT_FOUND`). `bench/pilot2_data.py --pilot4` writes their indices as `mask_turns` into each
conversation; the trainer (`render()` in `pilot3_train.py`, on the instance's copy under `~/lambda-run/remote/`) keeps those turns
in the context and leaves them out of the loss. The turn that corrects the call and the final answer stay in the loss:
that is the recovery the model should learn. Results that come from the machine or the person (`NET_NO_LINK`,
`USER_DECLINED`, `FILES_NONE`, `EXIT_NONZERO`...) are not self-caused and are not masked. Masking was chosen over dropping because
dropping would lose the conversations' recovery and 6 % of the mixture.
On pilot 3's mixture: 366 conversations (255 teacher, 109 replay hold the larger part of them) have 412 masked turns.

## 2. Service starts nobody checked are dropped

`unchecked_start()` in the same file: a `systemctl start|restart|reload|enable --now UNIT` (or `service UNIT start`) with no
later look at that unit (status, is-active, show, journalctl -u, list-units naming it; for a network unit also `net status`,
ping, curl, resolvectl) is dropped ("service started, never checked"); each unit started needs its own look. On pilot 3's
mixture: 20 conversations (15 teacher, 5 replay).

## 3. Split `bench/split-pilot4.json` (seed `osyr-pilot4-split-2026-12-11`, `pilot2_split.py --cover`)

Pilot 3 held out the class, state and use-case diagrams and the news add, remove and alert commands, so nothing taught
them. `--cover` takes the `COVER` groups (one per diagram `kind` value, one per news write command: add, remove, alert,
unalert, sources) and moves a whole unit to train until each group has a training kind; `HOLD` keeps the briefing kind
`news-parte` measured. Result: 440 kinds, train 329, dev 30, held out 81; every diagram kind value and news command
trained, diagrams still measured (c4lines, classes, step held out; context, rename dev) and news measured (parte and the
remove injection and its control). Leak check: 0. The measure-only languages (fr, ca, de, it, pt) of training kinds are
unused, as before. There is no extra file: the families written after pilot 2 are drawn with the rest.

## 4. The gate's stop signal

`bench/pilot2_gate.py` rule 5: a dev kind at 0 % in every fine-tuned candidate (`--dev-candidate DIR...`, once per
candidate; without it the `--ft` folders are the one candidate) while the base passes it at more than 0 prints
`STOP: dev kind collapsed: KIND` and the gate is not passed.

Tests: `tests/pilot4_cases.py`.
