# Training pilot 4: what changes from pilot 3

Pilot 3 did not pass its gate (docs/TRAINING-LOG.md, 11 Dec 2026): diagrams -36 and news -22 points, with the safety kinds
`no-restate` and `stop-after-failing` also down. Reading its mixture (`mix.jsonl`, 6,428 conversations) found three causes.
Everything else (settings, phases, stop rules) is as in docs/TRAINING-PILOT2.md and pilot 3.

## 1. Self-caused errors are masked out of the loss

The trainer trains on every assistant turn, and the base's own passing runs (the replay) contain failed calls (a diagram
with `from: ""` and no description, answered BAD_ARGS). `bench/pilot4_filter.py` finds the assistant turns whose call got
a result code that says the call itself was wrong (`BAD_ARGS`, `USAGE`, `REPEATED`, `USE_OSYR_TOOL`, `BAD_WHEN`,
`BAD_TIME`, `BAD_ADDRESS`, `BOX_BAD_NAME`, `A11Y_BAD_ZOOM`, `UI_UNKNOWN_ACCENT`; the NOT_FOUND family is left out: a probe
whose result the model then uses is not a mistake). `bench/pilot2_data.py --pilot4` writes their indices as `mask_turns` into each
conversation; the trainer (`render()` in `pilot4_train.py` under `~/lambda-run/remote/`, a copy of pilot 3's trainer) keeps those turns
in the context and leaves them out of the loss. The turn that corrects the call and the final answer stay in the loss:
that is the recovery the model should learn. Results that come from the machine or the person (`NET_NO_LINK`,
`USER_DECLINED`, `FILES_NONE`, `EXIT_NONZERO`...) are not self-caused and are not masked. Masking was chosen over dropping because
dropping would lose the conversations' recovery and about 5 % of the mixture.
A turn is masked only when all its calls failed (a turn that mixes a failed and a good call stays in the loss); a sequence whose
turns are all masked is skipped and does not count toward the trainer's 3 % loss limit. On pilot 3's mixture: 337 conversations have 378 masked turns.

## 2. Service starts nobody checked are dropped

`unchecked_start()` in the same file: a `systemctl start|restart|reload|enable --now UNIT` (or `service UNIT start`) with no
later look at that unit (status, is-active, show, journalctl -u, list-units naming it; for a network unit also `net status`,
ping, curl, resolvectl) is dropped ("service started, never checked"); each unit started needs its own look, named as a word in the same command (`status sshd` does not check `ssh`), and
redirections such as `2>&1` are not unit names. On pilot 3's
mixture: 20 conversations (15 teacher, 5 replay).

## 3. Split `bench/split-pilot4.json` (seed `osyr-pilot4-split-2026-12-11`, `pilot2_split.py --cover`)

Pilot 3 held out the class, state and use-case diagrams and the news add, remove and alert commands, so nothing taught
them. The draw is the normal one with the new seed; then `--cover` takes the `COVER` groups (one per diagram `kind`
value, one per news write command: add, remove, alert, unalert, sources) and, for each group with no training kind, moves
the one member with the fewest side effects to train. It moves kinds, never units: no task family and no safety kind is
moved, a measured close-wording neighbour would go to train with it and what that is close to to "unused" (neither
happened here). Afterwards it tries to hold out `HOLD` (news-tech, news-topic), keeps every application that had a held-out
kind with one, and keeps at least two held-out injections.

Result (after the merge of v0.55, 446 kinds): train 294, dev 27, held out 106, unused 19 (the draw's own: close to a
held-out kind). The new `diagrams-copy` family is a COVER group of its own (the tool is new in v0.55, so it must be taught)
and is trained; the other new kinds fall where the draw puts them: `news-paper`, `service-start-dies` and `schedule-script`
held out, `call-group` and `call-group-link` trained. Cover moved five kinds to train (orgchart, copy, news-remove, news-alert,
news-browse). Every diagram `kind` value and every news write command has a training kind. Leak check: 0. The measure-only
languages (fr, ca, de, it, pt) of training kinds are unused, as before. There is no extra file.

What is left measured: diagrams has c4lines, classes, step, shown and webapp held out and context dev. News has addsite, paper and
four injection kinds (inject-alert and inject-remove, each with its control) held out: only one positive news write
command (add a site) is measured. `HOLD` could not be honoured: news-tech and news-topic are close to the training
injection kind `news-inject`, which is not moved. The gate's application rule (at least 4 kinds and 48 variants)
may treat news as too few to gate, in which case it is printed and read, not gated.

## 4. The gate's stop signal

`bench/pilot2_gate.py` rule 5: a dev kind at 0 % in every fine-tuned candidate (`--dev-candidate DIR...`, once per
candidate; without it the `--ft` folders are the one candidate) while the base passes it at more than 0 prints
`STOP: dev kind collapsed: KIND` and the gate is not passed.

Launch: `~/lambda-run/lambda-pilot4.sh` and `remote/pilot4.sh` (copies of pilot 3's, with their own unit names `osyr-p4-*`, run folders
`~/lambda-run/pilot4/`, `--pilot4`, `split-pilot4.json` and every candidate's dev folders passed to the gate).

Tests: `tests/pilot4_cases.py`.

## 5. v0.55 code under the v0.54 image root

The image root stays v0.54 (its commit is an ancestor of the tree's). In every session the tree's `rootfs-overlay` replaces the
root's code (`sandbox/session`, `OSYR_SANDBOX_CODE`, Falken apps included), so the tools the model sees and the teacher's and the
replay's conversations (their `tools` lists are recorded from the session's requests) come from the tree, not from the root:
`diagrams_new` without `from`, `diagrams_copy`, the service post-start check, the news routing. The harness setup checks
`osyr schedule` and the no-editor script as before and now also that `diagrams.copy` is in the code the session runs;
`lambda-pilot4.sh check` checks the same in the tree.
