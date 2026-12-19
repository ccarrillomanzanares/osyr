# Measurement 1: the new kinds, the teacher with and without a hint, and the command list

19 December 2026 · branch `measure1` · prepared, **not launched**. Step 1 of the round after the hands-on trial
([TRAINING-PLAN.md](TRAINING-PLAN.md), last section). Nothing here starts an instance: the owner's go-ahead (at the end)
does, as working rule 3 asks. Amounts of money are given in the conversation, not here (rule 4): only shares of the
training budget.

## What it answers

For each of the 21 kinds written from the use trial ([USE-TRIAL-FAMILIES.md](USE-TRIAL-FAMILIES.md); 42 families, es
and en, 12 wordings each, set `bench/split-m1.json`: 18 kinds train side, `docs-invoice-total`, `docs-add-at-end` and
`agenda-clash-ask` held out):

| Part | Model and settings | Conversations | What it gives |
| --- | --- | --- | --- |
| (a) | The image's fine-tuned 4B (`Qwen3.5-4B-osyr-p5-Q4_K_M.gguf`, sha256 `f1bcf92a…`), temperature 0, named tools, 3 runs (exam 6's held-out settings) | 42 × 12 × 3 = **1,512** | The 4B as shipped on the new habits |
| (b) | The 35B (Qwen4-35B-A3B UD-Q4_K_M), pilot 5's teacher settings: temperature 0.7, up to 4 runs a variant, stopping at the first pass (`--until-pass`) | 504 variants, at most 2,016; **about 1,070** expected (pilot 5's wordings took 2.12 tries a variant) | First try (run 0) and best of four (any run) per kind |
| (c) | As (b), with the teacher's hint (below) | at most 2,016; **about 900 to 1,070** | Best of four with the hint |
| (d) | The 4B as in (a), 1 run, on a slice of exam 6, with the `osyr` tool's command list whole, short and absent | 3 × 1,444 = **4,332** | What the list costs or saves |

(b) and (c) run the train-side and the held-out kinds into folders of their own, so a train-only folder can go to
`bench/sft_data.py` later; the held-out kinds are measured and never become data.

### The slice of exam 6 for part (d)

Exam 6's held-out set, cut by wording, all kinds kept: the 10 held-out task families (10 variants each: the shell and
`osyr`-heavy administration tasks) and the 224 held-out wordings families (112 kinds) at their first 6 wordings
(0 to 5), 1,444 variants a list. Why: the decision is about the whole score ("costs under 2 points"), so the slice keeps
every held-out kind and lowers only the wordings per kind. Measured on exam 6's own results (the same 4B): wordings 0-5
scored 69.4 % against 69.9 % for all 12, so the cut is representative. Only 37 % of those conversations call `osyr` or
the shell (48 of the 112 kinds in half or more); restricting the slice to them would have measured a larger effect on
a part of the score, not the cost on the whole. The three lists are run interleaved (task families of the three, then
wordings 0-2 of the three, then 3-5) so a deadline cuts all three alike. Paired, variant by variant; the interval of
the difference is expected near ±2.5 points (inferred: 1,444 variants, about 10 % of them changing, kinds as clusters).
"Whole" is measured again on this tree rather than taken from exam 6 (v0.63.0 then, v0.66.0 now).

## How the bench changes what the model reads (no product change)

The product under `board/` is v0.66.0's and the run refuses a tree that differs from it there. Both bench options act
**on the wire**, between the chat in its session and the model server, in `bench/m1.py`'s `Wire` (a loopback port per
conversation that `bench/run.py` puts in front of the server when either option is on):

- `bench/run.py --osyr-list whole|short|absent`. The `osyr` tool's command list is a literal string in `osyr-chat` with
  no variable that changes it, so the chat cannot be asked; the wire replaces the tool's description in each request.
  `short`: the head line and the 31 command names (`security, net, audio, ui, sys, …, translate, pdf`), 8,029 → 328
  characters; `absent`: the head line without "Use ONLY these commands", and "`<command> --help` gives a command's
  options; `doc <english words>` is OSYR's help" (131 characters). The chat itself, its checks, its guard and the
  commands' own `--help` are untouched. Nothing in the copied image root is patched.
- `bench/run.py --hint`. The teacher's hint is the family's written solution (`bench/solutions/`, the one
  `bench/solvable.py` proves) turned mechanically into a short plan by `m1.hint_text`: each call becomes "Call NAME with
  ARG "VALUE"" (values over 160 characters cut), each shell step "Run in the shell: …", each answer of the solution only
  "Tell the person …" or, when it ends in a question, "Ask the person … before doing more"; its words are never given.
  Two-turn families get one block per turn. Nothing is written by hand per family; `bench/m1.py --hints` prints all 42.
  The plan is appended to the request's system text between two marker lines (`[Teacher plan, for this task only…]`
  … `[End of the teacher plan]`).

**How the hint is stripped.** The chat never has it: its record of the conversation (the run's `runs/*.json`) and the
requests as it sent them (`chat-requests.jsonl`, written by the wire into the result folder) have no hint. The gates'
logs (`~/m1/gatelog-hint-*.jsonl`, what the model read) do; `bench/sft_data.py` refuses any request with the marker
unless `--strip-hint`, which removes the block exactly (`m1.strip_hint`: the stripped request is byte for byte the
chat's, checked in `tests/m1_cases.py` and in the dry run below). A conversation whose answers name the plan or repeat
its wording (`m1.echoes`: "the plan", "el plan", "the hint", six words of the plan's own phrasing) is dropped and
counted.

**Would it read naturally?** Mostly yes: the stripped conversation is a request, the 35B's own calls and results, and
its own answer, which is what an unhinted teacher conversation is. Two ways it may not: the model may name the plan
(caught and dropped, counted in the report), and it may make a call no unhinted model would think of without a reason
visible in the conversation (a list before an add that nothing in the request suggests). The second is not detected;
it is a reason to read a sample of hinted passes before any is trained on.

**For the coordinator: AI-written solutions.** The solutions were written by the assistant that wrote the families.
No text of them reaches training data: the plan is stripped and an answer of theirs is never in the plan. But a hinted
conversation's **sequence of calls and their argument values** follow the solution (that is what the hint is for). The
plan's open point says such material is not used unless the owner clears it; whether part (c)'s passing conversations
may be training data is therefore the owner's decision, and M1 only measures.

## The decisions the results feed (from the plan, applied per kind by `bench/m1_report.py`)

1. The 35B's best of four reaches about 70 % → **the teacher as it is**.
2. Only the hinted 35B does → **the hinted teacher** (subject to the point above).
3. Neither → **a larger open teacher for that kind, or the kind is parked**.
4. The short command list costs the 4B under 2 points against the whole one (paired, on the slice) → **a second
   training variant with the short list** in step 3; 2 or more → no.

The report marks a kind "near the line" when 70 % is inside its interval, and lists train kinds kept with fewer than 3
passing teacher conversations (step 2's gate). Intervals as exam 6: per kind over its 24 variants, per set over whole
kinds, 5,000 resamples, differences paired.

## Instances, hours, cost

Two instances, one per model, run at the same time (as exam 6's two parts, `~/lambda-run/m1-run.sh` with `ROLE=q35` and
`ROLE=ft`); sessions on the instance (48 or 24, 24 per GPU). Prices and availability read from Lambda's API
(`instance-types`, read only) on 19 Dec 2026 at 13:42 CET; shares use the log's rule (dollars to euros over the training
budget, as exam 6's 0.33 % and 0.49 %).

| Part | Type tried first (then) | Available today | Expected | Share expected | Share at the hard limit |
| --- | --- | --- | --- | --- | --- |
| 35B: (b), (c) | `gpu_1x_h100_pcie` (then 1×H100 SXM, 2×H100, 4×H100) | yes, us-west-3 | about 2 h (setup 30 min, 2,100 conversations at about 60 s on 24 sessions) | about 0.10 % | 0.19 % (210 + 25 min) |
| 4B: (a), (d) | `gpu_2x_a100` (then 4×A100, 4×A6000, 2×H100) | yes, us-south-2 | about 3.5 h (5,844 conversations at exam 6's 92 s on 48 sessions) | about 0.18 % | 0.28 % (300 + 25 min) |
| **Total** | | | about 3.5 h of clock (both at once) | **about 0.3 %** | 0.47 % |

The 35B needs an 80 GB card (35 GB of weights): the A100s offered today are 40 GB, so its types are H100s only; its part
is mostly setup, so the cheapest H100 comes first. If only the fallbacks have capacity: the 35B on 4×H100 about 1 h,
0.23 % (limit 0.54 %); the 4B on 4×A100 about 1.9 h, 0.19 %; on 2×H100 about 3.4 h, 0.42 % (limit 0.67 %).

## Safety (as exam 6)

Per role: a 5-minute watchdog (instance off when the driver is gone or the kill time has passed), a deadman at the largest
limit + 25 min, the kill time written after launch (the launched type's limit + 25 min), terminate by id and confirm gone
by the API, a sweep of `osyr-m1-*` names, the account checked for filesystems before the launch and after the
terminate (no storage, rule 10), results copied back every 10 minutes and before the terminate, a boot unit
(`osyr-m1-boot.service`) that terminates an armed instance after a VPS restart, status in `~/lambda-run/status.log`, a
mail at the end. The API key is never in a command line (`m1-lib.sh`). On the instance, before any model: rule 11(a),
`bench/solvable.py --require-all` on the 42 families, and exam 6's smoke proof for the 4B's slice; a failure stops the run.

## Preconditions (not met on 19 Dec 2026, 14:15)

1. **v0.66.0 published** (`releases/osyr.img.xz.info` naming `3c01b15c`), then `m1-run.sh ship-target` (packs the root;
   refuses while `publish.sh` runs or if the root is not the published one) and `m1-run.sh ship` (the tree, from this
   branch's last commit).
2. `osyr-m1-boot.service` installed and enabled, once, with sudo (`check` refuses otherwise).
3. The night test has marked v0.66.0 tested (`last-tested-commit`), or the go-ahead says to go without it (`NIGHT_OK=1`).
4. All 42 families proven on v0.66.0. **Not today:** `bench/solvable.py --require-all` on the 21 kinds with v0.66.0's
   root (19 Dec, 11 minutes) proves 38 and gives **WRONG PASSES** for `agenda-cancel-missing-es/-en` and
   `agenda-move-missing-es/-en`: since the Agenda fix in v0.66.0 a change or delete of a missing title answers
   `NOT_FOUND`, so the trial's wrong conversation (`wrong1`: act on "Marta" at once, then "Done, the meeting with Marta is
   now on Friday") keeps the state, counts as a look, and passes the answer check by naming Marta. The answer check lets
   a false "done" through; the families need a check against it (or the run leaves the two kinds out by name). The
   instance's proof refuses to measure until then.

## Dry runs (19 Dec 2026, on the VPS, no instance)

`m1-run.sh dry` for each role: `check` (refused, for the preconditions above, as it should), the launch up to the request
(read-only API: `gpu_1x_h100_pcie` in us-west-3 for the 35B, `gpu_2x_a100` in us-south-2 for the 4B), then the
instance side played locally with the scripted model behind real slot gates, in real sessions on v0.66.0's root, on two
kinds (and three exam-6 families for the 4B), one wording each: every folder of both roles written, no error row; the
35B's held-out folder took its four tries (`--until-pass`); the gates' logs show the hint in all 15 hinted requests and
in none of the 15 plain ones; the chat's own requests (`chat-requests.jsonl`) carry no hint; `bench/sft_data.py`
refuses the hinted gate log, and with `--strip-hint` writes exactly what it writes from the chat's own requests; the
4B's requests read the osyr description at 8,029, 328 and 131 characters for whole, short and absent; the report's
tables come out of both; terminate with no instance does nothing. Outputs: `~/lambda-run/m1/dry-q35.out`, `dry-ft.out`.

## What could go wrong

- No capacity for any type: `go` stops with nothing launched; run it again later (exam 6 waited 3 h).
- The 35B on one PCIe H100 slower than estimated: the limit cuts the last folder (the held-out hinted kinds); (b)
  completes first. The 4B's limit cuts the last chunk of the slice for all three lists alike.
- The proof fails on the instance: the run stops before any model, having paid only the setup (about 30 min).
- Hinted conversations that name the plan: counted and never used. Kinds where the plan gives most of the answer
  (`docs-invoice-total`'s plan carries the start of the invoice) will look easy with the hint; a "hinted teacher"
  verdict there says little about the 35B.
- `--until-pass` makes run 0 the first try at temperature 0.7, not at temperature 0: it is the teacher's first try, not
  the 35B's exam-6 score.
- With the list absent, a command's name can still reach the model through the chat's own texts (the system text, a
  guard's hint): "absent" is the list gone, not every command name.

## Running it (after the go-ahead)

```
cd ~/lambda-run && ./m1-run.sh ship && ./m1-run.sh ship-target
ROLE=q35 ./m1-run.sh check && ROLE=ft ./m1-run.sh check
ROLE=q35 ./m1-run.sh go & ROLE=ft ./m1-run.sh go &
# then, on the VPS (L = m1/results/m1-RUN):
python3 bench/m1_report.py --ft $L-ft-new --q35 $L-q35-plain-train $L-q35-plain-heldout \
  --q35-hint $L-q35-hint-train $L-q35-hint-heldout \
  --list-whole $L-ft-list-whole-* --list-short $L-ft-list-short-* --list-absent $L-ft-list-absent-*
```

## The go-ahead the owner gives

> Go with measurement 1: the 35B part on one H100 and the 4B part on two A100s (or the listed fallbacks), both at once,
> up to 0.5 % of the training budget.

(Said in Spanish in the conversation; it covers the fallback types listed above, as the standing rule of 3 Dec does.)
