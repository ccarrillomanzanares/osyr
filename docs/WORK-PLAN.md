# Work plan (from 10 Dec 2026)

The queue of work to chain without stopping. The owner's only stop condition is the assistant's own usage credit
(stay under 60 % of it); otherwise each item ends by starting the next, with parallel agents. Decisions that are
the owner's (signing releases, opening ports or public services, spending outside the approved runs, security
approvals) are asked as short multiple-choice questions while the rest goes on.

## A. Releases (every 1–2 days, batched)

1. v0.53.0: published 10 Dec (image, file-by-file update, web); VirtualBox after it.
2. v0.54.0: private calls from OSYR (helper, `osyr call private`, verified contacts, spoken check code),
   `osyr schedule`, post-quantum sync v2, wifi `aspm=0` for the RTL8723BE, no interactive editors for the assistant.
   Build → QEMU (firstboot, system, falken) → publish → owner signs → publish again → VirtualBox.
3. After each release: the full test on Lambda at night (automatic), the owner's laptop test when it is on.

## B. Training (Lambda; test sessions run on the instance, never on the VPS)

1. Pilot 3, fast: one large instance runs the teacher, the sessions, both trainings and the gate (target 8–10 h
   instead of about 30). Teacher data filtered for interactive commands. Code under test: v0.54.
2. If the gate passes: the fine-tuned 4B in an image for the owner's laptop; minimal runs of stage 2 step 6
   (35B fine-tune, on-policy distillation, RL).
3. If it fails: read why, change the data, try again (up to three times), then decide with the owner.
4. Round 1 (January 2027) per docs/TRAINING-PLAN.md.

## C. The OS adapts to the model (continuous)

1. Every failure seen in a run or on the laptop becomes a family (es+en, fr/ca/de/it/pt measure-only).
2. For each failure, first ask which `osyr` command or Falken capability would make it hard to get wrong; build it.
   Known gaps: editing a systemd unit, editing a text file, creating an ssh key, committing in git.
3. Back-end against person's method for normal applications: run `bench/method` (branch `method`) on Lambda or the
   owner's laptop at night; decide the rule from the numbers.

## D. Private calls

1. v0.54: OSYR↔browser on the laptop with the real microphone and echo canceller; OSYR↔OSYR between two devices.
2. A call that really crosses the relay (strict network); then the relay-only option (hide your IP).
3. Video (milestone 3).
4. Android: `docs/MOBILE-HANDOFF.md` for the app's own session (calls and sync v2 are musts).

## E. Post-quantum elsewhere

1. Sync: done (v0.54).
2. Release signatures: a second, post-quantum signature (later, the owner said).

## F. Every night the owner's laptop is on

Speed, voice, the families of the day with the model under test, the update path (see the memory notes).
