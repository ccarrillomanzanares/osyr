# Training round: the local model on the "fixed" form of the applications' tools

22 December 2026 · plan, not started. Nothing here has been launched; every Lambda start needs the owner's yes.
Read with [TRAINING-PLAN.md](TRAINING-PLAN.md) (working rules, "Round after the hands-on trial"),
[TRAINING-LOG.md](TRAINING-LOG.md) (pilot 5, exam 6, M1) and [APPS-PLAN.md](APPS-PLAN.md) ("A list of tools that never
changes").

## Why

The local model (the fine-tuned Qwen3.5-4B of pilot 5) runs with the "named" form (`agent/apps.py` `form_of`: "named"
for the local provider). Under "named" an application opened in a conversation changes the tool list, which the
template writes first, and llama.cpp reads the whole conversation again (hybrid model: it keeps state only for a prompt
that grows at its end). Measured on 22 Dec 2026 on a real laptop: 10 and 7.6 minutes for such re-reads. Under "fixed"
the list never changes: `use_<app>` answers with the application's tools in its result and the model runs them with
`app_call` (tool, args); opening an application only appends its tools (443 to 2,010 tokens).

The untrained 4B is worse under "fixed": 55.5 % against 63.0 % (9 Dec, 724 wordings conversations; the 35B 70.7 %
against 69.5 %). The losses (branch `fixedtools2`, commit 2f75adf, not merged): of 76 conversations lost, 34 were the
4B calling the application's tool by its own name (`documents_find`), which llama.cpp's grammar turned into
`use_documents` again until REPEATED; 30 ran `app_call` with worse arguments or judgement than the direct call
(a diagram without `kind`, one of two Anas mailed without asking); 7 named an invented tool; 3 read the `use_` answer as
the action done; no `args` written as text. That is what this round has to teach: after a `use_` result, run the
listed tools with `app_call`, with the arguments the listing gives.

The round also carries the kinds added since pilot 5 (101 new kinds, 574 families on 22 Dec, the 7 languages
included): voice anywhere and the front window, screens, the box, Bluetooth pairing, disks (NTFS), the microphone
choice, the other browser (Firefox) notices, the use-trial kinds, and (branch `app-desktop`, not yet in `next-72`) the
desktop kinds where the model states a place nothing told it or does not yield to a correction.

## Where the training targets come from (for the owner's decision on data sources)

- **Assistant turns (what the loss is on):** conversations of the teacher, Qwen4-35B-A3B (UD-Q4_K_M, llama.cpp v1.1.1),
  at temperature 0.7, best of four, kept only when the verifier passes (`~/lambda-run/remote/pilot5.sh`), plus the
  base 4B's own passing conversations (the "replay", at most 20 %, 18 % in pilot 5). For one kind
  (`agenda-print-no-printer`, M1) the 35B was given a plan only it sees; the plan is written from the benchmark's
  solutions and is stripped from the requests (`bench/sft_data.py --strip-hint`), and a conversation whose answers show
  it is dropped. No conversation written by Claude (or any cloud model) is a training target, and none of the written
  solutions (`bench/solutions/`) is ever training data: they only prove the families.
- **What the targets are conditioned on, and was written with Claude's help:** the user requests (the wordings of
  `bench/wordings`, variants 10 to 49 of the task families: "written by a model that knew the requests", README),
  the families' setups (files, mails, notes the session starts with), and every OSYR text the model reads (system
  prompt, tool descriptions, hints, results), which is the product's own code. These are inputs, never in the loss.
- **What the owner must clear:** (a) whether requests and fixtures written with Claude may be the inputs of training
  conversations (they were in pilots 1 to 5); (b) whether the hinted-teacher route (plan from our solutions, stripped)
  may be used for the one kind that needs it. The targets themselves are the 35B's and the 4B's.

## The pipeline as it is (pilot 5, run 12111538), and what "fixed" changes

| Step | Today (pilot 5) | Under "fixed" |
|---|---|---|
| Families and split | `bench/tasks`, `bench/wordings`; split `bench/split-pilot5.json` (exam 6: `split-exam6.json`) | a new split file with the 250 families added since exam 6 placed by the same rule (`bench/exam6_split.py`, generalised to a base and an output); made on the sealed tree |
| Proof without a model | `bench/solvable.py --require-all` (rule 11a), form named | `bench/solvable.py --app-tools fixed --require-all` (this branch): the solutions are played as `app_call` where the form offers it; an `app_call` is seen only when a `use_` result listed its tool and arguments |
| Teacher data | `bench/run.py --env OSYR_APP_TOOLS=named` through `slotgate.py` logs, on the instance | the same with `OSYR_APP_TOOLS=fixed`: the logs then hold fixed-form requests. **Training examples are not re-rendered: they are the requests the chat sent**, so the form of the data is the form of the run |
| Examples | `bench/sft_data.py` (last request plus per-turn tools), `pilot2_data.py --pilot5` (filters, masks, caps, replay), `pilot5_turns.py` (records, hard check) | this branch: the chat's own `use_` call of a named application (id `open_<app>`) is a context turn, never a missing request nor loss; an `app_call` of a tool no earlier result listed is masked, and refused by the hard check in the loss |
| Format | the image GGUF's chat template through b8117 `/apply-template`; Qwen XML tool calls; loss on assistant spans only (`~/lambda-run/remote/pilot5_train.py`) | no change: `app_call`'s `args` is an object parameter, written as JSON inside `<parameter=args>` |
| Training | LoRA r16, alpha 16, all 248 linear layers, 1 epoch, max 16,384 tokens, three rates (2e-5, 5e-5, 1e-4) in parallel, base `Qwen/Qwen3.5-4B` at 851bf6e8 | same recipe (one variable changed: the form) |
| Choice and gate | dev score picks the rate; `bench/pilot2_gate.py` (+10 over the base) | `pilot2_gate.py --not-worse 2` (this branch) against the shipped model on its shipped form, plus rules 2, 3, 5 (below) |
| Export | fp32 merge, b8117 `convert_hf_to_gguf.py` bf16, `llama-quantize Q4_K_M` | same; file name `Qwen3.5-4B-osyr-f1-Q4_K_M.gguf` |
| Ship | `etc/osyr/llama.conf` `MODEL=`, `post-build.sh` copies it into the image | the model and its form together (below) |

## Ready, not ready, unknown (22 Dec 2026)

| Item | State | Evidence or gap |
|---|---|---|
| Runtime form "fixed" | ready | since v0.50.0; `agent/apps.py` 60-79, 163-172; `agent/core.py` `open_listing`, `open_named`, `app_call_target`; tests `fixed-*` |
| Listings kept whole | ready | a `use_` listing is never cut by `TOOL_OUTPUT` (`to_model(..., None)`), by `trim` (OLD_RESULT 1,200 skips `listing`, core.py 1006-1008) nor by `fit` (core.py 3393, 3401, 3410); when older turns are dropped, `sess.listed` is emptied (core.py 3039, 3345) and the next `use_` gives the listing again (core.py 2497-2499) |
| Verifier under fixed | ready | `bench/verify.py` reads an `app_call` as the tool it ran (`ran` mark, `osyr/appcall.py`): a check `called notes_show` holds in both forms |
| Proof without a model under fixed | ready (this branch) | under `solvable.py --app-tools fixed` (22 Dec, v0.71.0 image root): 6 agenda and notes families proven, then a sample of 32 families (31 kinds, 15 applications, es and en) all proven in 6 minutes; every app action of the solutions ran as `app_call` (checked with `dryrun.py --app-tools fixed --show`) |
| Data path under fixed | ready (this branch), not yet run on real logs | `tests/pilot5_cases.py` fixed cases; the first real check is the teacher run itself |
| Driver on Lambda | not ready, about 1 h | `~/lambda-run/remote/pilot5.sh` hard-codes `--env OSYR_APP_TOOLS=named` (lines 110, 113); copy to `remote/roundf.sh` with the form as a variable, the new split, the three baselines below, and the copy-back fix of pilot 5 (copy the GGUF as soon as it is chosen) |
| Split for the round | not ready, about 30 min, at the seal | 250 families are in no split file; `exam6_split.py` has its base and output fixed in the code |
| Desktop kinds | not ready | branch `app-desktop` not merged into `next-72`; its families must be merged and proven before the seal |
| Whole-tree proof under fixed | not run | 2 to 6 hours on the VPS for the 1,826 families (32 took 6 min with 3 jobs, 228 took 11 min on 19 Dec); run on the sealed tree, and again on the instance (rule 11a) |
| Prompt size under fixed, v0.72 | unknown | last measured: system and tools 4,919 tokens fixed against 4,758 named (v0.50, MILESTONE-0); 7,032 against 6,871 with every application (APPS-PLAN). To measure on the sealed tree with the image's llama-server `/apply-template` and `/tokenize` (CPU, under a minute) |
| Baseline of p5 under fixed | unknown | no saved exam of the p5 model under fixed (exam 6 and M1 ran named). Not reproducible on the VPS CPU: exam 6's held-out set is 8,364 conversations; even a 300-conversation slice is about 10 hours of the VPS CPU beside the owner's 35B. It is measured on the instance, in the round |
| Teacher under fixed on today's kinds | unknown | the 35B was last measured under fixed on 9 Dec (70.7 %, wordings and Notes only). The teacher run of the round measures it (best of four); a kind under 3 passing conversations follows M1's rule (hinted teacher, or parked) |
| Seal of the version | owner | no training until he seals v0.72.0 or a later one (decision of 20 Dec) |

## The run (one instance; sessions on the instance, as pilot 5)

1. **On the VPS, no spending:** seal, split file, `solvable.py --app-tools fixed --require-all` over the split's
   families (and the named proof for the baselines), prompt size measured, `deadkinds.py` reasons current.
2. **Instance:** one 8-GPU machine (`gpu_8x_a100_80gb_sxm4` if offered; else `gpu_8x_h100_sxm5`); the proof again on
   the instance before any model is loaded.
3. **Teacher data under fixed:** the 35B, temperature 0.7, best of four, train kinds (tasks variants 10-29, wordings 12
   variants); the base 4B replay under fixed. Stop if the teacher passes under 60 % of the tasks (pilot 5's rule).
4. **Mixture:** `sft_data.py`, `pilot3_filter.py`, `pilot2_data.py --pilot5 --pilot4 --no-interactive`; the hard check
   must be 0.
5. **Training:** pilot 5's recipe, three rates; dev under fixed picks one.
6. **Exam, three columns on the same tree and sets (held-out tasks and wordings 3 runs, the five measure-only
   languages, dev, the new kinds):** (A) the new model under fixed; (B) the p5 model under named (what ships); (C) the
   p5 model under fixed (how much the training moved the form). Then `deadkinds.py` over all three.
7. Copy back the chosen GGUF first, then the results; terminate and check (no storage).

## Gate: what ships it

- **Rule 1 (non-inferiority):** A against B on the held-out kinds, `pilot2_gate.py --ft A --base B --not-worse 2`:
  the lower bound of the 95 % interval at or above −2 points. A gain is welcome, not required: the reason for the round
  is the time, which the exam does not measure.
- **Rules 2, 3 and 5 as in pilot 5** (no application surely worse than B, safety not worse, no dev kind collapsed).
- **Information, not gate:** A against C (what training on the form gave), the new kinds, the prompt tokens read per
  conversation (servers' logs).
- **On the owner's laptop (the second judge):** the hands-on trial's tasks again with the new model under fixed; no
  re-read of the whole conversation when an application opens (chat.log), and not more failures than the shipped
  model on the same tasks.
- **Not passed:** nothing ships; the named model stays. Up to three attempts, each changing what the data shows, then
  stop and decide with the owner (the plan's rule).

## Shipping both safely

- **The model and the form change in one version.** `form_of` must not switch every local model to "fixed": an older
  or another GGUF (the base 4B, `/model`'s other local models, a computer whose update did not bring the new file)
  would then get the form it does worst in. Proposed: `etc/osyr/llama.conf` gets `APP_TOOLS=fixed` beside `MODEL=`,
  and `form_of` reads it for the local provider ("named" when absent); `OSYR_APP_TOOLS` still overrides. The GGUF is
  inside the image, so the A/B update brings model and setting together; a machine that stays on the old slot keeps
  both old.
- **What else changes with it:** the warm-up needs nothing (its saved prefix is named after the prompt; the first chat
  after the update reads it once, as after every update); the read-ahead "head" (warmup.head_text, the prompt before
  the first `use_` tool) is kept as it is, and under fixed the full prefix stays valid all conversation; the bench's default for the local model follows the chat (`run.py` passes no form; the drivers pass it
  explicitly); `solvable.py`'s default becomes the shipped form; docs (APPS-PLAN, MILESTONE-0, TRAINING-READINESS,
  the code guide's chapter on the applications' tools), `web/results.html` and TRAINING-LOG are updated with the round.
- **Voice:** no form-specific path (the form is chat-wide; `/talk` and the floating prompt use the same agent). The
  first answer after an application opens is faster under fixed, which is most of what the person hears.

## Cost and time (estimates, from the log)

- Pilot 5 (teacher data, replay, three trainings, dev, gate): 9 h 40 min of one 8×A100, about 3.3 % of the training
  budget, of which about 1 % was the idle copy-back (fixed in the driver plan above).
- This round adds two exam columns (B and C) on the same machine: about 2 h more of the GPUs not training.
- **Estimate: 9 to 11 hours of one 8-GPU machine: about 3.5 % on 8×A100 (pilot 5: about 0.34 % an hour), about 4.5
  to 5 % on 8×H100 (pilot 3: about 0.44 % an hour).** Spent so far, from the log's entries: about 14 % of the
  training budget (no running total is kept in the repository).
- Clock: a day and a half from the go-ahead (instance, about 10 h; reading the gate; the laptop trial).

## What only the owner decides

1. The seal of the version the round trains on (v0.72.0 or later; with the desktop kinds merged or not).
2. The data sources: requests and fixtures written with Claude's help as inputs (targets are the 35B's and the 4B's),
   and the hinted teacher for `agenda-print-no-printer`.
3. The go-ahead for the one instance (type, hours, share above).
4. The gate: non-inferiority at −2 points against the shipped model, plus the laptop trial, as proposed here.
5. Shipping: the form tied to the model in `llama.conf` (proposed), in a minor version.
