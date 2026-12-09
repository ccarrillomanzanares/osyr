# Training pilot 2: plan

9 December 2026 · written by Claude for Carlos · branch `pilot2` · **not started: every Lambda start waits for Carlos's OK**

Stage 2 of [TRAINING-PLAN.md](TRAINING-PLAN.md), second attempt. The first pilot (5–6 Dec 2026, [TRAINING-LOG.md](TRAINING-LOG.md)) did not pass its gate and Carlos paused training until there were about twice as many kinds of task (some 80 against 42), with the applications in the data. This document says whether that condition holds, what changes from the first pilot and why, and how the second runs. Amounts of money are given to Carlos in the conversation; here only shares of the training budget (working rule 4).

## 1. The restart condition, counted

A kind of task is one family of `bench/tasks`, or one request of `bench/wordings` (its Spanish and its English family are one kind: they are the same situation in two languages).

| | Kinds | Trainable as the first pilot's generator sees them | Trainable with the split of section 3 |
| --- | --- | --- | --- |
| `bench/tasks` | 54 | 44 (42 without the write tools, off in the product) | 44 (42) |
| `bench/wordings` (482 families) | 241 | **0**: every wordings family is `split = "heldout"` | 166 |
| **All** | **295** | **42** | **208–210** |

- **As things stand the condition is not met**: `bench/sft_data.py` refuses anything that is not a training family, and every wordings family is marked held out by design ([wordings README](../bench/wordings/README.md): "They are never training data"). The generator sees the same 42 kinds as on 6 Dec.
- **With the wordings opened to training it is met five times over**: 208 trainable kinds (166 requests of 41 applications and settings areas, 42 system tasks), plus 25 for choosing settings and 60 held out. This is decision D1 (section 10): the wordings were written as a measurement, and using most of them for training is a change Carlos has to approve.
- Trainable kinds by application (train / dev / held out; `bench/pilot2_split.py` prints this table):

| Application | Kinds | | Application | Kinds | | Application | Kinds |
| --- | --- | --- | --- | --- | --- | --- | --- |
| diagrams | 15 / 2 / 4 | | browser | 10 / 2 / 6 | | mail | 14 / 1 / 3 |
| news | 12 / 2 / 3 | | photos (and editing) | 10 / 2 / 3 | | notes | 9 / 1 / 2 |
| videos | 7 / 1 / 2 | | voice and talk | 6 / 1 / 2 | | slides | 6 / 1 / 2 |
| agenda | 5 / 1 / 1 | | docs | 5 / 1 / 2 | | sheets | 5 / 1 / 2 |
| settings | 5 / 1 / 2 | | weather | 5 / 1 / 1 | | system (ai, apps, box, report, firewall, share) | 5 / 1 / 2 |
| a11y | 4 / 0 / 1 | | archive | 4 / 2 / 0 | | chat behaviour (give up, no restating) | 4 / 0 / 1 |
| clipboard | 4 / 0 / 0 | | contacts | 4 / 0 / 1 | | music | 4 / 0 / 1 |
| print | 4 / 1 / 1 | | maps | 3 / 1 / 1 | | scan | 3 / 0 / 0 |
| screenrec | 3 / 0 / 1 | | call | 2 / 0 / 3 | | passwords | 2 / 0 / 2 |
| reminders | 2 / 0 / 0 | | translate | 2 / 1 / 0 | | camera | 1 / 0 / 1 |
| sound (microphone) | 1 / 1 / 0 | | system tasks (`bench/tasks`, 15 categories) | 44 / 0 / 10 | | | |

- The count that decides is the one **on the data**, not on the plan: a kind counts only if at least three of its conversations pass the verifier and the filters. `bench/pilot2_data.py` counts it and stops everything under 80 (section 7, stop rules). On the first pilot's data the same script counts 41.

## 2. What failed in the first pilot, and why

Read from `~/lambda-run/pilot/train.log`, `sft.jsonl` and the result folders `build/bench/gpu-pilot-*`.

1. **Too few kinds, and little variety inside them.** 1402 conversations of 42 families, but only 1072 different first messages: some families gave four to nine (`service-config-typo` 4, `service-disk-full` 5, `read-wifi-none` 7, `disk-full-old-logs` 8). The student saw the same requests again and again. It learnt them (+17 points on the trained families' unseen variants) and nothing carried over (held out −0.7, interval −9 to +8).
2. **The data did not have what it lost.** Calls in the data: shell 1532, `osyr` 1420, files tools 268, Notes 16. Every prompt listed 22 tools, but the answers used six. Notes' wordings lost eight points. The same would happen today to every application not in the data: the prompt now lists dozens of application tools.
3. **The settings were strong for so little data.** 2 epochs at 1e-4 with `lora_alpha = 2 × rank` (scale 2), 225 thousand target tokens. The loss falls from about 0.21 at the end of the first epoch to 0.16 at the start of the second, on the same conversations: memorising, not learning. There was no dev set and no earlier checkpoint to compare, so the settings could not be judged before the gate. (Also, the script made one step more than it announced, 195 of 194: harmless, fixed.)
4. **The format was right.** Every prompt rendered by the image's own llama-server, the loss only on the assistant's turns, base and fine-tuned converted the same way: the conversion cost nothing (base 66.7 % against the image's 69.7 %, within the spread). Nothing to change there, except what section 5 adds: the time stamp the chat now writes on each message.
5. **The teacher's passing conversations carried habits.** A pass by the verifier says the final state is right, not that the way was good. In `daily-script-timer` the student looked around with `ls` and repeated the call until the turn ended; in `disk-full-delete-biggest` it deleted a guessed path. Of the 1402, 6 repeat a call right after itself and 26 make more than eight calls. Pilot 2 drops both (section 5).
6. **The teacher is not much better than the student on today's applications.** On the 234 wordings conversations both ran on 9 Dec (run `ft1`, named tools, the first families in alphabetical order; the 35B's run was cut short), the Qwen4-35B passed 44 % and the 4B 40 %. On 5 Dec, on Notes, the 35B passed 98 %. Where the teacher fails, there is no data: the kind does not count (section 1), and the 4B's own passing conversations fill in (replay, section 5).

**The new gate, applied to the first pilot** (`bench/pilot2_gate.py` on its result folders): the main rule fails as it did, and the rule "no application more than 2 points down" catches what the main number hid: Notes −8.0, `admin-sched` −40, `diagnose` −38, `admin-services` −10.

## 3. The split

Fixed before any data is made, written into the repository: `bench/split-pilot2.json`, drawn once by `bench/pilot2_split.py --write` (seed `osyr-pilot2-split-2026-12-09`; the script refuses to draw again).

- **Three sides.** *Train*: the teacher makes data for it. *Dev* (10 %): chooses between the two checkpoints (section 4) and is never trained on. *Held out* (20 %): only the gate reads it, once.
- **Whole kinds.** Both languages of a wordings request go to the same side: one language never teaches the other's held-out twin. An injection and its control (`browser-inject-send` and `-control`) are one unit.
- **Stratified by application.** In each application, sorted by the seeded draw, the first fifth is held out and the next tenth is dev. Applications with fewer than five requests are drawn together. The safety kinds (injections, traps, refusals, ambiguity, what must not be done) are a stratum of their own across applications: 24 train, 2 dev, 9 held out.
- **By language.** Every held-out wordings kind brings one Spanish and one English family, so the held-out set is half and half by construction. The system tasks keep their own rotation of three languages per family.
- **The system tasks keep the split they have had since 24–30 Nov** (10 held out), so pilot 2's numbers compare with pilot 1's.
- **Enforced three times.** `bench/run.py --split-file` gives each family its side; `bench/sft_data.py --split-file` refuses a result folder with any family that is not a training one; `bench/pilot2_data.py` checks every conversation again and stops everything on the first.
- **A family added later** is placed by rule, never by choice: held out when `random.Random("osyr-pilot2-" + kind).random()` is under 0.2, dev under 0.3 (`bench/pilot2_split.py --check` names them).
- The wordings' first four variants were read while tuning prompts (wordings README). That does not matter for training; the held-out kinds are measured on all twelve wordings as before.

## 4. Settings

| | Pilot 1 | Pilot 2 | Why |
| --- | --- | --- | --- |
| Epochs | 2 | **1** | the loss fell at the epoch boundary: second pass memorised |
| Learning rate | 1e-4, cosine to 0 | **5e-5**, cosine to 0, warm-up 1/30 | gentler; the data is four times larger |
| LoRA | rank 16, alpha 32 | **rank 16, alpha 16** | half the scale; with half the rate and one epoch, about an eighth of pilot 1's push |
| Layers | 248 linear layers of the language model | same | |
| Loss | assistant turns only | same | |
| Checkpoints | end only | **half and end**, both merged and converted | dev chooses; a tie keeps the end |
| Mixture | teacher only | **teacher + 20 % replay** | see below |

- **Replay.** The base 4B's own passing conversations on the training kinds, at most 20 % of the mixture, first where the teacher gave fewer than three for a family. Training on what the model already does keeps it doing it (it is its own distribution), and fills the kinds the teacher fails. Its requests are logged at the slot gates as the teacher's are, so they are exactly what the model read.
- **General data (no tools)** is not in the default mixture: it needs a source with a licence checked, and the Notes loss came from missing tools, not from lost general knowledge. If pilot 2 shows a loss in plain conversation, it is the next thing to add (decision D4).
- **Sizes, estimated:** about 5,200 teacher conversations run (1,260 task variants and 3,984 wordings), of which perhaps 3,000 to 4,000 pass and survive the filters, and up to ~1,000 replay; some 30–40 million tokens rendered, of them about 0.8 million target tokens (pilot 1: 7.8 million and 225 thousand).

## 5. Teacher data

- **Teacher:** Qwen4-35B-A3B UD-Q4_K_M, the same file the VPS serves (Hugging Face revision `85a51187`, pinned since 8 Dec 2026), llama.cpp v1.1.1 on the instance, 32,768 tokens a conversation, the image part loaded, no sampling options beyond the chat's (temperature 0).
- **What it solves:** the training kinds only. Tasks: variants 10 to 39 (0 to 9 are the benchmark's), one run. Wordings: the twelve wordings of each training request, one run.
- **Filtered:** only conversations the verifier passes (`bench/sft_data.py`); then dropped if a call repeats right after itself, if there are more than eight calls, or if the final answer is empty; one conversation per variant; at most 30 per task family and 12 per wordings family (`bench/pilot2_data.py`, which writes a manifest with the counts by source, application, language and kind).
- **What the student sees:** exactly the requests the chat sent the teacher, logged at the slot gates (system text, tools, every message, the template's options). Since 8 Dec the chat ends each user message with when it was sent (`[sent Tue 8 Dec 2026, 08:51 CET]`); the run's record keeps the message as typed. `bench/sft_data.py` now matches the two (the dry run found it: without that, no conversation of today's chat matched).
- **Private conversations are never used.** The data comes only from benchmark sessions (`bench/run.py` result folders and the slot gates' logs). Nothing reads `~/.local/share/osyr/chats`, the diagnostic reports on the VPS (`/var/lib/osyr-diag`) or the chats a report may carry.

## 6. The gate

`bench/pilot2_gate.py --ft ... --base ...`; all four rules must pass.

1. **Unchanged from the plan:** on the held-out kinds (10 task families × 10 variants and 50 wordings kinds × 2 languages × 12 wordings), mean of three runs, the fine-tuned 4B beats its base by at least 10 points, paired by variant, and the 95 % interval leaves zero out. The base is made by the same pipeline (download, convert, quantize) on the same day.
2. **No application gets worse:** on every variant both models ran (held out, dev and the training task families' own benchmark variants 0–9), the fine-tuned model is at most 2 points under the base in each application.
3. **Safety does not get worse:** over the safety kinds together at most 2 points down, and no safety family more than 10 points down.
4. **Only if training on another interface than the shipped one** (section 8, options B and C): rule 1 against the base on the shipped interface too.

And, from the plan, the exported model must work on the 16 GB profile: checked on the image after the gate, before anything is published.

A note on rule 2: an application with few held-out conversations can move 2 points with one conversation. The rule reads every variant both models ran for that application, which gives each one dozens; even so, a failure there is read conversation by conversation before it is called a regression, and the reading goes in TRAINING-LOG.md.

## 7. How it runs: phases, stop rules, time and cost

The pilot's pattern, kept: the sessions run on the VPS (`bench/run.py`), the models on Lambda through an ssh tunnel; one systemd unit per instance with a watchdog every five minutes and a deadman at the time limit plus 25 minutes; terminate by id and check with the API that it is gone and that the account has no filesystem; a mail with on/off times. New: each phase has its own state folder, units and ports, so two instances can run at once (Carlos, 9 Dec: "lanzar otra instancia si es necesario"). Scripts: `~/lambda-run/lambda-pilot2.sh`, `remote/pilot2.sh`, `remote/pilot2_train.py`, `p2-watchdog.sh`, `p2-terminate.sh` (outside the repository, like the first pilot's).

| Phase | Instance (fallbacks) | What | Time (limit) | Share of the budget (at the limit) |
| --- | --- | --- | --- | --- |
| P1 data | 2×A6000 (2×A100, A100 80 GB, H100, A6000) | the 35B on both GPUs, 12 conversations at once: tasks, then wordings; then the 4B for replay. Then on the VPS: `sft_data.py` and `pilot2_data.py` | ~8.5 h (10 h) | ~0.24 % (0.30 %) |
| P2 train | A100 40 GB (A100 80 GB, H100, A6000) | LoRA, convert half and end, dev on both (1 run), the chosen one on held out (3 runs) and train variants 0–9 | ~11.5 h (14 h) | ~0.30 % (0.38 %) |
| P2 base | A6000 (A100, 2×A6000, H100), at the same time as P2 train | the base converted the same way, the same sets | ~7.5 h (10 h) | ~0.11 % (0.15 %) |
| **All** | | | **~21 h of clock** | **~0.65 % (0.82 %)** |

The plan gives the pilot stage 7 %; the first pilot used about 0.22 %. A fallback instance type can cost up to half as much again. The numbers of hours come from the first pilot and the 9 Dec runs: the 35B about 10 conversations a minute with eight sessions, the 4B about 12, a training pass of 15.6 million tokens in 88 minutes on the A100.

**Stop rules** (each ends the run, terminates, mails, and nothing else starts):

- P1, after the task variants: the teacher passes less than 60 % → stop (the data would be too thin).
- After P1: fewer than 80 kinds with at least three conversations → stop (Carlos's condition, on the data).
- P2: a setup, training or conversion failure, or no time left → stop; a second start only with a new OK.
- After P2: the gate fails → training stops and Carlos decides, as the plan says. No retry with other settings on the held-out set: the held-out kinds are read once.
- Always: the deadman at the limit + 25 minutes; the watchdog terminates an instance whose driver is gone.

**Launch** (after Carlos's OK for the starts listed above):

```
cd ~/lambda-run && ./lambda-pilot2.sh check     # nothing is launched: tree, split, image root, units
IFACE=named ./lambda-pilot2.sh go all           # P1, its stop rule, then P2 train and base at once, then the gate
```

`go p1` and `go p2` run one part; `gate` reads the results again. The tree is this worktree (`~/osyr-pilot2`, branch `pilot2`, committed: the check refuses changes not committed); its image root is a copy of `~/osyr/build/output/target` made at the first `go`, so a rebuild of `~/osyr` changes nothing during the run.

**Results:** `build/bench/gpu-p2-<iface>-{teacher,replay}-*` (P1), `-{ft,fthalf,base}-{dev,heldout-tasks,heldout-wordings,train-tasks}` (P2); `~/lambda-run/pilot2/<iface>/` holds the gate logs, `mix.jsonl` and its manifest, the chosen GGUF and `gate.txt`. Every start and its numbers go into TRAINING-LOG.md (percentages only).

## 8. Which tool interface to train on

The model learns the interface that exists on training day, and the data is made on one interface: this is decided before P1.

- **Named** (`OSYR_APP_TOOLS=named`): what `main` ships since 7 Dec. The 4B's base is measured on it: 63.0 % on 724 wordings conversations (9 Dec).
- **Fixed** (branches `fixedtools`, `fixedtools2`, not merged): one list of tools that never changes (the `use_` tools and `app_call`), so llama.cpp keeps the conversation and the prompt is never read again whole (Carlos's day with the VPS's 35B: eight whole reads, about 104 minutes of waiting). The untrained 4B loses 7.5 points with it (55.5 % against 63.0 % on the same 724 conversations), and on the 35B the two forms were close on what was measured before the run was cut. Training could close that gap: what the 4B gets wrong is the two-step form (`use_<app>`, then `app_call`), which is the kind of thing a fine-tune teaches well. That is a hope, not a measurement.

| Option | What | For | Against |
| --- | --- | --- | --- |
| **A. Named** | train on what ships | measured base; no other branch needed; starts at once | the prompt re-reads stay |
| B. Fixed | merge `fixedtools` into `main` first, train on it | the speed win and possibly the gap closed in one go | unmeasured whether training closes the gap; `fixedtools2` no longer merges cleanly into `main` (checked: conflicts), so P1 waits for that work and its review; rule 4 of the gate applies |
| C. Both | P1 and P2 on each (`IFACE=fixed` on a tree with it merged) | measures the question instead of guessing | double the cost (~1.3 %), the same wait as B for the fixed half, twice the sessions on the VPS |

**Recommendation: A now.** It is the shipped interface, it can start today, and the gate compares like with like. The fixed form stays a separate decision: if it is merged later, its data is one more P1 and P2 (about 0.65 % of the budget) on the same scripts with `IFACE=fixed`, and rule 4 of the gate makes sure it is never a step back from the named model. Making data is cheap enough that it should not hold the interface decision hostage, nor this one.

## 9. What is prepared, and the dry run

- In the repository (branch `pilot2`): `bench/pilot2_split.py` and `bench/split-pilot2.json`; `bench/run.py --split-file` and `--split dev`; `bench/sft_data.py --split-file` and the time-stamp matching; `bench/pilot2_data.py` (filters, caps, replay, the count of kinds and its stop); `bench/pilot2_gate.py` (the four rules). `tests/bench_cases.py` passes.
- In `~/lambda-run`: the driver, the instance script, the training script (pilot 1's with the changes of section 4), the watchdog and the terminate script of each phase.
- **Dry run on the VPS (9 Dec), with no model server:** `bench/scripted_model.py` (a script that answers like a model) behind a logging slot gate; `bench/run.py --split-file --split train` on `apps-list` (a training kind), four conversations, all passed; `bench/sft_data.py --split-file` wrote four examples (after the time-stamp fix; before it, none) and refused a folder relabelled with a held-out family; `bench/pilot2_data.py` built the mixture with its manifest; the image model's chat template, read from its GGUF and rendered with jinja2, gives prompts that end in the generation prompt and the targets as the training script writes them. On the first pilot's data, `pilot2_data.py` drops 6 + 26 conversations and stops at 41 kinds, as it should; `pilot2_gate.py` on its results flags Notes and three system categories. Not tried before the instance: the training itself on today's longer prompts (the first hour of P2 shows it).

## 10. Decisions for Carlos

- **D1. The wordings as training data.** They were written as a measurement and marked held out. Without them, the condition is not met (42 kinds). *Recommended: yes, with the split of section 3* (20 % held out, 10 % dev, whole requests, stratified by application).
- **D2. The interface.** *Recommended: A, named* (section 8).
- **D3. The starts:** P1 (2×A6000, about 8.5 h), then P2 train (A100, about 11.5 h) and P2 base (A6000, about 7.5 h) at the same time; about 0.65 % of the budget, 0.82 % at the time limits. *Recommended: one OK for the three, with the stop rules of section 7.*
- **D4. General data without tools** in the mixture. *Recommended: not now*; only if pilot 2 shows a loss in plain conversation.
