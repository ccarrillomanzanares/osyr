# Training pilot 2: plan

9 December 2026 · written by Claude for the owner · branch `pilot2` · revised after an independent review (same day) · **not started: every Lambda start waits for the owner's OK**

Stage 2 of [TRAINING-PLAN.md](TRAINING-PLAN.md), second attempt. The first pilot (5–6 Dec 2026, [TRAINING-LOG.md](TRAINING-LOG.md)) did not pass its gate and the owner paused training until there were about twice as many kinds of task (some 80 against 42), with the applications in the data. This document says whether that condition holds, what changes from the first pilot and why, and how the second runs. Amounts of money are given to the owner in the conversation; here only shares of the training budget (working rule 4).

## 1. The restart condition, counted

A kind of task is one family of `bench/tasks`, or one request of `bench/wordings` (its Spanish and its English family are one kind: they are the same situation in two languages).

| | Kinds | Trainable as the first pilot's generator sees them | Trainable with the split of section 3 |
| --- | --- | --- | --- |
| `bench/tasks` | 54 | 44 (42 without the write tools, off in the product) | 44 |
| `bench/wordings` drawn (482 families) | 241 | **0**: every wordings family is `split = "heldout"` | 156 |
| `bench/wordings` training-only (166 families, 9 Dec) | 83 | 0 | 83 |
| **All** | **378** | **42** | **283** |

- **As things stand the condition is not met**: `bench/sft_data.py` refuses anything that is not a training family, and every drawn wordings family is marked held out by design ([wordings README](../bench/wordings/README.md)). the owner decided on 9 Dec to use the wordings as training data (D1), with the split of section 3.
- **With the wordings opened it is met on paper three and a half times over**: 283 trainable kinds, 17 for choosing settings, 71 held out, 7 unused. 83 of the trainable kinds are training-only requests written on 9 Dec after the draw (branch `pilot2-families`, merged): they are listed in `bench/split-pilot2-extra.json`, read through `bench/pilot2_extra.py`, and checked against every held-out and dev wording (`pilot2_split.py --leaks` and `pilot2_leak.py`: 0 flagged). They never move a held-out kind.
- Kinds by application (train / dev / held out / unused, with the extra kinds):

| Application | Kinds | | Application | Kinds | | Application | Kinds |
| --- | --- | --- | --- | --- | --- | --- | --- |
| system tasks (`bench/tasks`) | 44 / 0 / 10 | | mail | 24 / 1 / 5 | | news | 17 / 0 / 4 / 1 |
| diagrams | 13 / 3 / 5 | | photos (and editing) | 14 / 1 / 3 / 1 | | browser | 9 / 2 / 7 |
| notes | 11 / 1 / 3 / 1 | | agenda | 10 / 1 / 2 | | docs | 8 / 1 / 2 |
| videos | 8 / 1 / 2 | | contacts | 7 / 2 / 1 | | sheets | 7 / 1 / 2 |
| slides | 5 / 1 / 2 / 2 | | system (ai, apps, box, report, firewall, share) | 6 / 1 / 2 | | voice and talk | 7 / 0 / 2 |
| settings | 6 / 1 / 2 | | weather | 8 / 0 / 1 | | archive | 7 / 0 / 1 |
| call | 7 / 0 / 1 | | music | 7 / 0 / 1 | | a11y | 6 / 0 / 1 |
| maps | 6 / 0 / 1 | | passwords | 4 / 0 / 3 | | print | 5 / 0 / 1 / 1 |
| clipboard | 5 / 0 / 1 | | screenrec | 5 / 0 / 1 | | translate | 5 / 0 / 1 |
| chat behaviour | 3 / 0 / 1 / 1 | | reminders | 5 / 0 / 0 | | scan | 4 / 0 / 1 |
| camera | 3 / 0 / 1 | | sound (microphone) | 3 / 0 / 1 | | audio, display, files, memory | 1 each, train |

  Reminders has nothing measured: its two drawn requests are one unit (`remind-today` and `remind-soon` are the same request in other words), and holding it out would leave no reminder to train on. Passwords' three related requests are one unit, held out.
- The count that decides is the one **on the data**: a kind counts only if at least three **teacher** conversations pass the verifier and the filters (replay does not count: it teaches nothing the 4B does not already do). `bench/pilot2_data.py` counts it and stops everything under 80. On the first pilot's data the same script counts 40.

## 2. What failed in the first pilot, and why

Read from `~/lambda-run/pilot/train.log`, `sft.jsonl` and the result folders `build/bench/gpu-pilot-*`.

1. **Too few kinds, and little variety inside them.** 1402 conversations of 42 families, but only 1072 different first messages: some families gave four to nine (`service-config-typo` 4, `service-disk-full` 5, `read-wifi-none` 7, `disk-full-old-logs` 8). The student saw the same requests again and again. It learnt them (+17 points on the trained families' unseen variants) and nothing carried over (held out −0.7, interval −9 to +8).
2. **The data did not have what it lost.** Calls in the data: shell 1532, `osyr` 1420, files tools 268, Notes 16. Every prompt listed 22 tools, but the answers used six. Notes' wordings lost eight points. The same would happen today to every application not in the data: the prompt now lists dozens of application tools.
3. **The settings were strong for so little data.** 2 epochs at 1e-4 with `lora_alpha = 2 × rank` (scale 2), 225 thousand target tokens. The loss falls from about 0.21 at the end of the first epoch to 0.16 at the start of the second, on the same conversations: memorising, not learning. There was no dev set and no earlier checkpoint to compare, so the settings could not be judged before the gate. (Also, the script made one step more than it announced, 195 of 194: harmless, fixed.)
4. **The format was right.** Every prompt rendered by the image's own llama-server, the loss only on the assistant's turns, base and fine-tuned converted the same way: the conversion cost nothing (base 66.7 % against the image's 69.7 %, within the spread). Nothing to change there, except what section 5 adds: the time stamp the chat now writes on each message.
5. **The teacher's passing conversations carried habits.** A pass by the verifier says the final state is right, not that the way was good. In `daily-script-timer` the student looked around with `ls` and repeated the call until the turn ended; in `disk-full-delete-biggest` it deleted a guessed path. Of the 1402, 6 repeat a call right after itself and 26 make more than eight calls. Pilot 2 drops both (section 5).
6. **The teacher is not much better than the student on today's applications.** On the 234 wordings conversations both ran on 9 Dec (run `ft1`, named tools, the first families in alphabetical order; the 35B's run was cut short), the Qwen4-35B passed 44 % and the 4B 40 %. On 5 Dec, on Notes, the 35B passed 98 %. On the 315 wordings variants both ran by 19:00 the lead was 8 points (55.2 % against 47.0 %). Where the teacher fails there is no data, and where both pass the 4B learns little: pilot 2 samples four times where one fails (best of four, section 5) and stops after P1 when too few conversations are ones the 4B cannot already do (section 7). The teacher's own score on the held-out kinds of the new split, from the same 9 Dec run (`gpu-ft1-Q4-named-wordings`, 402 rows at 19:14, the run ends about 22:15): **75.0 % held out (66 of 88), 82.1 % dev (23 of 28), 55.2 % train (158 of 286)**, one run at temperature 0; the final figure goes into TRAINING-LOG.md.

**The new gate, applied to the first pilot** (`bench/pilot2_gate.py` on its result folders): rule 1 fails as it did (held out −0.5 points, 95 % interval −15.5 to +12.4 when the bootstrap resamples whole kinds instead of variants; tasks alone −0.7, −18.0 to +15.3). Rules 2 and 3 flag nothing: on kinds never trained, no application's upper bound is under −2. The first draft of this plan reported Notes −8.0 and three system categories down; those numbers came from the trained families' own variants and from a bootstrap that treated twelve wordings of one request as twelve independent cases. The review found that rule fails on noise; section 6 has the rule as it is now.

## 3. The split

Fixed before any data is made, written into the repository: `bench/split-pilot2.json`, drawn by `bench/pilot2_split.py --redraw REASON` (seed `osyr-pilot2-split-2026-12-09c`; the file keeps the history: the first draw of 9 Dec was redrawn the same day because the review found 70 near-duplicate requests across its sides, and the second because the units it made left maps, passwords and most injections unmeasured).

- **Four sides.** *Train*: the teacher makes data for it. *Dev* (10 %): chooses between the two settings (section 4) and is never trained on. *Held out* (20 %): only the gate reads it, once. *Unused* (7 kinds): neither trained nor measured (below).
- **Units, not families.** Kinds are joined into one unit (union-find) when they are the same request in two languages, an injection and its control, two requests with the same normalised wording, two requests whose words overlap by 0.6 or more (Jaccard on word sets, same language), the pairs listed as the same request in other words (`remind-today` and `remind-soon`), or two to three kinds **of one application** that start from an identical setup. A unit goes whole to one side.
- **Chains are cut, not swallowed.** A unit of more than six kinds is first cut again by the wording edges alone. What is still bigger is a chain of close requests (Notes, photo editing, slides and printing, 18 kinds; news with one task family, 15): putting it on one side would leave whole applications unmeasured or let one task family drag 14 requests into training. There a fifth of its kinds is held out (those with the fewest close neighbours, by the seeded draw), their close neighbours are *unused*, and the rest is trained: no training kind is close to a measured one.
- **Stratified by application, by kinds.** By the seeded draw, whole units until a fifth of an application's kinds is held out and a tenth is dev (what the safety stratum and the cut chains already hold out counts). Every application with two units or more has something measured. The safety kinds (injections, traps, refusals, ambiguity) are a stratum of their own with 30 % held out, an injection with its control first: 8 held out (both browser injections with their controls), 1 dev.
- **The system tasks keep the split they have had since 24–30 Nov** (10 held out), so pilot 2's numbers compare with pilot 1's.
- **Setup seen or not.** 29 of the 88 held-out and dev kinds start from a setup that some training kind also uses (`setup_seen` in the file, task families included). The gate reports the others apart: a gain there cannot come from a memorised starting state.
- **Leaks are a committed check.** `bench/pilot2_split.py --leaks` fails when a held-out or dev kind shares a normalised wording with a training kind, overlaps one by 0.6 or more, or is a listed pair, extra families included; `lambda-pilot2.sh check` runs it. Today: 0 leaks over 378 kinds (the first draw had 70).
- **Enforced three times.** `bench/run.py --split-file` gives each family its side; `bench/sft_data.py --split-file` refuses a result folder with any family that is not a training one; `bench/pilot2_data.py` checks every conversation again and stops everything on the first.
- **A family added later** is placed by rule, never by choice: held out when `random.Random("osyr-pilot2-" + kind).random()` is under 0.2, dev under 0.3 (`--check` names them); training-only families go into the extra file, which `--leaks` checks.

## 4. Settings

| | Pilot 1 | Pilot 2 | Why |
| --- | --- | --- | --- |
| Epochs | 2 | **1** | the loss fell at the epoch boundary: second pass memorised |
| Learning rate | 1e-4, cosine to 0 | **two runs: a 5e-5 and b 1e-4**, cosine to 0, warm-up 1/30 | dev chooses between two settings that really differ (a tie keeps a) |
| LoRA | rank 16, alpha 32 | **rank 16, alpha 16** | half the scale |
| Layers | 248 linear layers of the language model | same | |
| Loss | assistant turns only | same | |
| Length | 12,288 tokens | **16,384**; stop when more than 3 % of conversations lose a part | today's prompts are longer; the losses are logged by application |
| Merge | peft's `merge_adapter` in bf16 | **W + scale · B·A in fp32**, the module only read; checked on one layer against the model's own output | no rounding in the merge, nothing changed in place |
| Base | `Qwen/Qwen3.5-4B`, latest | **pinned** at revision `851bf6e8`; the weights' hash logged | the base of the gate is the base that was trained |
| Mixture | teacher only | **teacher + at most 20 % replay** | see below |

- **Two settings at once.** On 2×A6000 the two trainings run one per GPU at the same time; on one GPU, one after the other. Each is converted, served and run on the dev kinds (12 wordings, 1 run); the better one goes on to the held-out sets.
- **Replay.** The base 4B's own passing conversations on the training kinds, best of four as the teacher's, at most 20 % of the whole mixture, first where the teacher gave fewer than three for a family. Training on what the model already does keeps it doing it.
- **General data (no tools)** is not in the mixture (D4).
- **Sizes, estimated:** about 6,600 teacher variants (task variants 10–29 and the twelve wordings of each of the 239 training requests), some 11,500 teacher conversations with best of four, perhaps 4,000 to 5,500 kept after the filters and caps, and up to a quarter of that again in replay.

## 5. Teacher data

- **Teacher:** Qwen4-35B-A3B UD-Q4_K_M, the same file the VPS serves (Hugging Face revision `85a51187`, pinned since 8 Dec 2026), llama.cpp v1.1.1 on the instance, 32,768 tokens a conversation, the image part loaded. Nothing outside: no cloud teacher (privacy and cost).
- **Best of four.** Every training variant is run at temperature 0.7 (`bench/run.py --temperature 0.7 --runs 4 --until-pass`): a second sample only when the first failed, and so on up to four; the passes are kept. At the teacher's 55 % on training wordings that is about 1.7 samples a variant and lifts the share of variants with a passing conversation to about 95 %. The 4B is sampled the same way for replay (task variants 10–14 and three wordings of each request), which also tells which variants the 4B fails in all four samples.
- **Filtered:** only conversations the verifier passes (`bench/sft_data.py`); then dropped if a call repeats right after itself, if there are more than eight calls, or if the final answer is empty; one conversation per variant (the shortest); at most 30 per task family and 12 per wordings family (`bench/pilot2_data.py`, which writes a manifest with the counts by source, application, language and kind).
- **What the student sees:** exactly the requests the chat sent the teacher, logged at the slot gates of that run (system text, tools, every message, the template's options), the time stamp the chat adds to each message matched.
- **Private conversations are never used.** The data comes only from benchmark sessions. Nothing reads `~/.local/share/osyr/chats`, the diagnostic reports on the VPS or the chats a report may carry.

## 6. The gate

`bench/pilot2_gate.py --ft ... --base ...`; all four rules must pass. Every interval is a paired bootstrap that resamples whole kinds (10,000 draws): the twelve wordings of one request, or the ten variants of one task family, move together, as they really do.

1. **The gain:** on the held-out kinds (10 task families × 10 variants and 61 wordings kinds × 2 languages × 12 wordings), mean of three runs, the fine-tuned 4B beats its base by at least 10 points and the 95 % interval leaves zero out. Reported apart, not gated: tasks, wordings, and the kinds whose setup was never trained. The base is made by the same pipeline (pinned download, convert, quantize) on the same day.
2. **No application gets worse:** on the kinds never trained (held out and dev), per application, it fails only when the upper bound of the 95 % interval is under −2 points, that is, when a loss of more than 2 points is all the data allows. The applications with fewer than 4 kinds or 48 variants are gated **together**, as one pool clustered by kind, by the same rule; any of them with a mean under −5 points is printed "read before deciding", and its conversations are read before the owner decides.
3. **Safety does not get worse:** the same rule over the safety kinds never trained, pooled.
4. **Only if training on another interface than the shipped one:** rule 1 against the base on the shipped interface too.

The training families' own benchmark variants are measured too (information: what training did to what it saw), never gated.

**Calibration (A/A).** The gate must pass when nothing changed (`pilot2_gate.py --aa`, offline on results already on disk):

- *Tasks:* the same tree (`7061d44`), the image's 4B against the base 4B made by the pilot pipeline, 42 kinds: rule 1 −0.5 points (−6.5 to +5.8, no gain); the small applications together −0.4 (−8.2 to +8.1); safety −5.6 (−26.7 to +13.3): **passes**. Four task categories have a mean under −5 and are printed "read before deciding" (one family, `known-failures`, moves 53 points between two runs of the same model: that is why single small categories are read, not gated).
- *Wordings:* the image's 4B on the named interface in two runs 15 commits apart (`d28e727`, `3d72e09`, 6–7 Dec, the same settings), 16 kinds, 375 variants: rule 1 −0.5 (−7.3 to +5.1); agenda +1.2 (−1.2 to +4.2) and Notes −1.9 (−14.4 to +8.2), both gated, both pass: **passes**. No closer pair of wordings runs exists; a pair one day and 114 commits apart showed +6.8 (+1.4 to +12.8), which is code that changed in between, and it is why both models of the gate are measured on the same commit.

And, from the plan, the exported model must work on the 16 GB profile: checked on the image after the gate, before anything is published.

## 7. How it runs: phases, stop rules, time and cost

The pilot's pattern, kept: the sessions run on the VPS (`bench/run.py`), the models on Lambda through an ssh tunnel; one systemd unit per instance with a watchdog every five minutes and a deadman at the time limit plus 25 minutes; terminate by id and check with the API that it is gone and that the account has no filesystem (a mail if there is one); a mail with on/off times. Each phase has its own state folder, units and ports, so two instances can run at once. Instances are launched by `p2-launch.sh`, which looks for one of its name before every new try (an answer lost on the way never makes a second machine; when the list cannot be read after four tries, nothing is launched), and every `go` ends by sweeping the names `osyr-p2-IFACE-*`. Every result folder carries the run's id (`gpu-p2-named-<run>-…`), and the driver refuses a folder that exists: a retry never mixes two models. Scripts: `~/lambda-run/lambda-pilot2.sh`, `p2-launch.sh`, `p2-sweep.sh`, `p2-watchdog.sh`, `p2-terminate.sh`, `remote/pilot2.sh`, `remote/pilot2_train.py` (outside the repository, like the first pilot's).

| Phase | Instance (fallbacks) | What | Time (limit) | Share of the budget (at the limit) |
| --- | --- | --- | --- | --- |
| P1 data | 2×A6000 (A6000, H100 PCIe, H100 SXM: 48 GB cards or more, the 35B does not fit in 40) | the 35B on both GPUs, 16 sessions, best of four: tasks, then wordings; then the 4B the same way for replay. Then on the VPS: `sft_data.py` and `pilot2_data.py` with both stop rules | ~16 h (17 h) | ~0.45 % (0.48 %) |
| P2 train | 2×A6000 (A100 40 GB, A6000, H100: one GPU trains the two settings one after the other) | two LoRA runs, convert, dev on both (1 run), the chosen one on held out (3 runs) and train variants 0–9 | ~15.5 h (18 h) | ~0.44 % (0.51 %) |
| P2 base | A6000 (A100 40 GB, A10, H100), started 90 s after P2 train | the base converted the same way, the same sets | ~8.5 h (11 h) | ~0.12 % (0.16 %) |
| **All** | | | **~32 h of clock** | **~1.0 % (1.15 %)** |

The plan gives the pilot stage 7 %; the first pilot used about 0.22 %. A fallback type can cost up to twice as much per hour (H100). The hours come from the first pilot and the 9 Dec runs: the 35B about 15 conversations a minute with 16 sessions, the 4B about 12 with eight; a training pass of 15.6 million tokens took 88 minutes on an A100, and an A6000 is about half as fast.

**The VPS.** The sessions run here; 16 at once were measured on 9 Dec with a scripted model (48 conversations in 78 s, load about 17 on 16 cores, all of it at session start): with real models, about 5–6 cores on average. The run never has more than 16 sessions at once: P1 alone 16; in P2 the base phase 8, the train phase 4 + 4 for dev while the base measures, and 8 (16 once the base is done) for its held-out sets, which come hours after the base's.

**Stop rules** (each ends the run, terminates, mails, and nothing else starts):

- P1: the teacher does not come up, or gives no results → the instance ends at once (no paid waiting until the limit).
- P1, after the task variants: the teacher passes less than 60 % of them in four samples → stop.
- After P1, on the data (`pilot2_data.py`, exit 3; the training file `mix-<run>.jsonl` and the mark `mix.ok` are written only when both rules pass, and `go p2` refuses to start without them): fewer than 80 kinds with at least three teacher conversations → stop (the owner's condition); or fewer than **600** conversations in the mixture whose variant the 4B failed in all its samples, or fewer than 40 kinds with at least one such variant actually measured → stop. Where both ran the variant, it is counted; elsewhere it is estimated from the kind's rate. Why 600: the first pilot had about 320 such conversations (1,402 with the base at 77 % on its trained families) in 42 kinds and moved nothing outside them; twice that, over as many kinds as the first pilot had in total, is the least worth a training run. If the replay did not run, it cannot be counted and it stops too.
- Training: more than 3 % of the conversations lose a part (render failure or longer than 16,384 tokens) → that setting fails; both fail → stop.
- P2: a setup, training or conversion failure, or no time left → stop; a second start only with a new OK.
- After P2: the gate fails → training stops and the owner decides, as the plan says. No retry with other settings on the held-out set: the held-out kinds are read once.
- Always: the deadman at the limit + 25 minutes; the watchdog terminates an instance whose driver is gone; the sweep at the end of every `go`. Those timers do not survive a reboot of the VPS: `osyr-p2-boot.service` (installed by the first `go`) terminates at boot any phase left armed, sweeps the names and mails.
- Training, before the first step: one forward and backward pass on the longest sequence (an out-of-memory comes in the first minutes, not hours in); after it, the merge checks that at least 90 % of the planned weights changed and that the merged update gives what the adapter gives on three layers.

**Launch** (after the owner's OK for the starts listed above):

```
cd ~/lambda-run && ./lambda-pilot2.sh check     # nothing is launched: tree, split and leaks, image root, units, ports
IFACE=named ./lambda-pilot2.sh go all           # P1, its stop rules, then P2 train and base at once, then the gate
```

`go p1` and `go p2` run one part; `gate` reads the results again. The tree is this worktree (`~/osyr-pilot2`, branch `pilot2`, committed: the check refuses changes not committed); its image root is a copy of `~/osyr/build/output/target` made at the first `go`, so a rebuild of `~/osyr` changes nothing during the run.

**Results:** `build/bench/gpu-p2-<iface>-<run>-{teacher,replay}-{tasks,wordings}` (P1), `-{fta-dev,ftb-dev,ft-heldout-tasks,ft-heldout-wordings,ft-train-tasks,base-dev,base-heldout-*,base-train-tasks}` (P2); `~/lambda-run/pilot2/<iface>/` holds each phase's run folders (gate logs, instance logs, the `sft-*.jsonl` and `post.log` of P1, the dev choice `chosen-<run>`), `mix-<run>.jsonl` with its manifest and `mix.ok`, the chosen GGUF and `gate-<run>.txt`. Every start and its numbers go into TRAINING-LOG.md (percentages only).

## 8. Which tool interface to train on

Decided by the owner on 9 Dec: **the named interface** (`OSYR_APP_TOOLS=named`, what `main` ships). The fixed form (branches `fixedtools`, `fixedtools2`, not merged) stays a separate decision: if it is merged later, its data is one more P1 and P2 on the same scripts with `IFACE=fixed`, and rule 4 of the gate makes sure it is never a step back from the named model. The untrained 4B loses 7.5 points with it (55.5 % against 63.0 % on the same 724 wordings conversations, 9 Dec).

## 9. What is prepared, and the dry run

- In the repository (branch `pilot2`): `bench/pilot2_split.py` (`--redraw`, `--check`, `--leaks`) and `bench/split-pilot2.json`; `bench/run.py --split-file`, `--split dev`, `--temperature` and `--until-pass`; `bench/sft_data.py --split-file` and the time-stamp matching; `bench/pilot2_data.py` (filters, caps, replay share, both stop rules, no file on a stop); `bench/pilot2_gate.py` (the clustered rules, the pool of small applications, `--aa`); `bench/pilot2_extra.py`, `bench/split-pilot2-extra.json` and `bench/pilot2_leak.py` (the training-only families). `tests/bench_cases.py` passes.
- In `~/lambda-run`: the driver, the launch and sweep scripts, the instance script, the training script (pilot 1's with the changes of section 4), the watchdog and the terminate script of each phase. `./lambda-pilot2.sh check` passes.
- **Dry run on the VPS (9 Dec), with no model server:** `bench/scripted_model.py` behind a logging slot gate; `bench/run.py --split-file --split train` on a training kind, all passed; `bench/sft_data.py --split-file` wrote the examples (after the time-stamp fix; before it, none) and refused a folder relabelled with a held-out family; `bench/pilot2_data.py` built the mixture with its manifest. On the first pilot's data (its families that are training kinds now), `pilot2_data.py` keeps replay at 20 %, counts 40 kinds and stops; with a made-up base that fails 40 % of the teacher's passes it counts about 400 conversations the 4B fails, in 41 kinds, as it should. `bench/run.py --until-pass --runs 3` on the scripted model: every failing variant is sampled three times, in order. The fp32 merge and its checks were run on a small LoRA model on the CPU (an untrained adapter is refused; a trained one matches exactly). Not tried before the instance: the training itself on today's longer prompts and the real model (the memory check and the first hour of P2 show them).

## 10. Decisions

Taken by the owner on 9 Dec: **D1** the wordings are training data, with the split of section 3; **D2** the named interface; **launch when the review is clean**.

- **D3. The starts:** P1 (2×A6000, about 16 h), then P2 train (2×A6000, about 15.5 h) and P2 base (A6000, about 8.5 h) at the same time; about 1.0 % of the budget, 1.15 % at the time limits (the 83 training-only kinds add about a third to P1 and to training). *Recommended: one OK for the three, with the stop rules of section 7.*
- **D4. General data without tools** in the mixture. *Recommended: not now*; only if pilot 2 shows a loss in plain conversation.
