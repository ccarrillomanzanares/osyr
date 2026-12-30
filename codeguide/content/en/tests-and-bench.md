---
id: tests-and-bench
title: Tests, the QEMU harness and the benchmark
short: Tests & benchmark
summary: How OSYR is checked: the native test suites, the image tests in QEMU, the assistant's benchmark of task families and verifiers, and the data made for training.
order: 200
kind: piece
files:
  - tests/
  - bench/
  - sandbox/
  - scripts/bench-setup.sh
  - scripts/bench-gzip-runs.py
  - scripts/check-private-names.sh
  - scripts/codeguide-build.py
  - codeguide/
commit: 5207964c
---

## Why this piece exists {#why}

OSYR is a whole operating system plus an assistant that changes the system on request. A mistake in either can lock
a person out, lose files or let the assistant do harm. Three different questions need three different kinds of check:

1. **Does the code do what it was written to do?** Fast tests that need no model, no root and no virtual machine.
2. **Does the finished image work as an operating system?** The image started in [[glossary#qemu|QEMU]] (a program that pretends to be
   a computer), with real services, a real disk and a real login.
3. **Does the assistant do the right thing when a person asks?** A benchmark of everyday requests, judged by what
   really changed on the machine, not by what the assistant said.

A fourth piece of work, **training** a better model, uses the benchmark's conversations; it has its own plan
(`docs/TRAINING-PLAN.md`) and this chapter only shows where the benchmark ends and training begins.

:::why
Nothing here trusts a program's word for its own success. A test passes because the state of a folder, an account or
a service is as expected afterwards. The benchmark's verifier never reads the terminal text; it reads the files and
settings before and after, and the saved conversation. This is what makes a number comparable between two models, or
between two versions of OSYR.
:::

## The native test suites {#native}

The folder {{dir:tests/}} holds one file per subject, named `NAME_cases.py` (about 170 of them: `people`,
`homekey`, `slowpc`, `trace`, `update`...). Each one is a plain Python program with its own small `check` function.
It prints the cases that fail and exits with 1 if any did, so it can be run alone:

```sh
python3 -B tests/people_cases.py
python3 tests/cases.py people homekey      # a few suites, a few at a time
python3 tests/cases.py                     # all of them
python3 tests/cases.py --list
```

{{file:tests/cases.py}} is the runner for all of them. It starts each suite as its own process (`one`), four at a
time (`--jobs`), gives each 1,800 seconds (`--timeout`) and prints one line per suite, plus the end of the output of
the ones that failed or ran out of time. Its header says why it exists: the image's own test run listed only some
suites, and one that nobody remembered to run failed for a day unseen (since v0.64.0 that run's native phase runs
them all too). **Before merging into the main branch, this
whole run must pass.**

Two more files belong to the model's side of the tests. `tests/toolcmds_cases.py` compares the commands in the `osyr` tool's text with the parser's ([[assistant]]). `bench/dead-kinds.json` lists the benchmark kinds whose failures were our fault (for example a command missing from that text), so their scores say nothing about a model until they are measured again; `bench/exam6_split.py` writes the split of exam 6.

The browser has suites of its own. Most of them run no real browser: a fake Firefox (a small C program put where
OSYR Browser would be) starts the real native host, the suite runs the real link in its own process and plays the
extension, and {{file:tests/doubles/osyr_fox.py}} runs the `osyr` commands against it.

- `tests/browser_cases.py`: the capabilities as `osyr` commands and chat tools, the chat's rule on addresses the person
  did not type, a press in a turn that read a page, and the pieces of the image (the reader, the refusals of `policy.c`,
  sway's keys), with the made-up shop of `tests/doubles/browser_fake.py` ([[falken-apps#browser-asks]]). A silent
  reader and a sway that never shows the window check that one call answers inside the host's limit
  ([[falken-apps#call-time]]).
- `tests/grant_cases.py`: the person's yes for a page ([[falken-apps#grants]]): the link refuses what was not allowed,
  the chat asks, nothing is kept on disk.
- `tests/otherbrowser_cases.py`: the launcher (`osyr/other_browser.py`), whether the browser is old, the policies, and
  what the docs and the person's texts say.
- `tests/otherbrowser_b_cases.py`: the link's `engine.sock` and who may connect, the native host, and the extension's
  rules (run when a JavaScript engine is found), including that `policy.js` decides like `policy.c`.
  `tests/otherbrowser_engine_cases.py`: the browser's tools through the link. The engine is the one named in
  `OSYR_JSC`, or else the build's own host shell, `osyr-qjs` ([[build-and-image#defconfig]]). It also checks that the
  native host puts the browser's processes back at their place when memory runs out.
- `tests/osyr_browser_pkg_cases.py`: the package, the post-build step, the policy file and `check-osyr-browser.py`
  ([[build-and-image#browser]]), with made-up folders and a stand-in for `readelf`.
- `tests/browser_sealed_cases.py`: removing the earlier browser changed nothing the model reads but what was meant. It
  runs the same fixed list on an older commit's tree and on this one and demands the same bytes, except a written list.
- `tests/certbridge_cases.py`: OSYR Browser signs with the person's certificate through the vault.
  `tests/clientcert_cases.py`: reading a `.p12`, what the vault keeps and answers, the commands, and no leak into logs.
- `tests/hwtest_cases.py`: the web test of `osyr-hwtest`. `tests/oldfirefox_cases.py`: when the old downloaded copy of
  Mozilla's Firefox may be removed. `tests/tabkey_cases.py`: Super+Left and Super+Right between the browser's tabs.
- `tests/appnames_cases.py` (the names people say for the browser), `tests/app_list_cases.py`,
  `tests/browser_linkwait_cases.py` (the wait for the link), `tests/browser_engine_cmd_cases.py` (the old
  `osyr browser engine` is an unknown command) and `tests/consent_slash_cases.py` (a chat command typed at a question).

With `OSYR_TEST_BROWSER` set to an unpacked OSYR Browser, `tests/browserback_cases.py` (back and forward with nothing to
go to) and the end-to-end cases of `certbridge_cases.py` also run on the real browser, headless.

Some newer pieces have suites of their own, each with a pretend system: `tests/screenlayout_cases.py` plays a pretend sway for the remembered layout of the screens ([[desktop#screens]]) and, in v0.72.0, for the checked change of `osyr/outputset.py` ([[desktop#verified]]): a sway that answers yes and changes nothing while two screens are lit, and one that never changes anything (`tests/screen_cmd_cases.py`, `tests/display_cases.py` and `tests/a11y_cases.py` check what each command answers), `tests/memorder_cases.py` checks the memory order and `tests/llamawake_cases.py` the waking and unloading of the local model ([[model-server]]).

The weekly build has `tests/weekly_cases.py` (v0.72.0): the decision logic of `scripts/weekly-review.py`, `scripts/weekly-build.py` and `scripts/weekly-guard.py` ([[build-and-image#weekly]]) on fake data, never a real build. `tests/box_cases.py` gained the cases of the box's microphone grant (`mic-*`: refused to the assistant and without a terminal, one program by its file, its own container and sound server, never the box's), and `tests/vm-checks.sh` its `box-microphone-*` checks for the booted image ([[the-box#terminal]]).

Four merges after v0.71.0 (they arrive in v0.72.0) brought suites and changes of their own. `tests/micpick_cases.py` (the microphone OSYR listens with, `osyr/micpick.py`; [[voice#micpick]]) has its cases in groups named in its header: `rule-*` (a chosen microphone, else a connected headset's, else the default; a chosen one that is missing is said, never replaced), `parse-*` (`pw-dump`, `pw-cli ls Node`, a headset's profile), `pin-*` (every recorder is pinned to its microphone), `cmd-*` (`osyr audio mic list|use` and `audio status`) and `talk-*` (conversation mode: a lost microphone stops the listening and says so on screen and aloud; a headset that comes later is offered once and never taken by itself). The doubles grew with it: the `pw-dump`, `pw-cli` and volume doubles of {{file:tests/doubles/hw.py}} know a headset's steady source (`bluez_input.ADDRESS`) and a node by its id, and `tests/ptt_cases.py`, `tests/meeting_cases.py`, `tests/bt_cases.py` (the `SOUND_GOES` hint of `osyr bt connect`), `tests/miclevel_cases.py` and `tests/voice_cases.py` follow the one rule. `tests/warmup_cases.py` covers the local model's saved prompt ([[model-server]]): the account's uid in the saved file's name, the new "head" kind (the prompt before the first application tool, saved apart and restored when the tool list changes), the guard's pruning to the 3 newest of each kind and account (`prune`), and that the llama.cpp patch `0001-server-checkpoints-cleared-with-prompt.patch` is hooked in `external.mk` and clears a slot's checkpoints with its prompt (`llama_patch`; it is also tried against the built source when a build tree exists); `tests/laptopfix_cases.py` checks that an update carries the newest head with the newest prefix, and (since v0.73.0) the head alone too (`update-head-alone`: the read-ahead saves the head first, and a slow computer may have no whole prefix yet), and that the read-ahead's limit is 900 seconds (`WARM_LIMIT`, 300 until v0.72.0). For disks, `tests/disk_cases.py` plays a volume Windows left dirty (the pretend mount refuses a read-write mount) and a disk that could not be opened, file errors in the CLI (`FILE_ERROR`) and the vault's export refusing an unwritable place before any password is asked (`tests/passwords_cases.py`); {{file:tests/doubles/disks.py}} writes the notes `osyr-automount` would have left for such parts, and `tests/vm-checks.sh` only checks that the image has the `ntfs3`, `exfat` and `vfat` drivers (`disk-driver-*`), since it cannot make an NTFS volume. For the vault's fill in the browser, `tests/otherbrowser_engine_cases.py` covers the fill with the person's vault key while the browser is in front.

Four more pieces of the same version (v0.72.0) have suites too. `tests/app_desktop_cases.py` covers `osyr app move|where` and `osyr app run --desktop` ([[falken-apps]]) against a pretend sway built in the file: the desktop a window really is on is read again from sway's tree, and a sway that answers yes and moves nothing gives `APP_MOVE_FAILED`, never "done". A window title in it holds a secret that must never reach a result or the log. The swaymsg double in {{file:tests/doubles/hw.py}} learned the same: other windows of the session (`desktop.windows`, such as the browser's), which screen each desktop is on (`desktop.outputs`, `desktop.shown`), `desktop.stuck` (success and no move: the 2014 laptop's graphics driver did that to screens) and a `bench-window` command the benchmark's stand-in browser uses. `tests/vm-checks.sh` has `app-move-*` and `app-where*` checks that look at sway's real tree in the booted image. `tests/pairfix_cases.py` covers `osyr ai add` and `ai pair` against a stand-in server that answers like the ones that failed (a key in `X-API-Key`, an address that needs `/v1`, a CDN's 403): the address checked before any request (`AI_BAD_URL`), the advice by kind of failure, the reason kept in `tools.log`, and `AI_UNKNOWN_PROVIDER` listing what exists. The review fixes added cases to `tests/disk_cases.py` (the notes' mode and owner, a bogus partition beside an opened one left out), `tests/passwords_cases.py` (export on a file system with no hard links, stale temporary files, `LINK_NOT_OURS`, the reminder once), `tests/diag_cases.py` (`FILE_ERROR` only for the person's own files: a missing program or file of OSYR's own stays `INTERNAL_ERROR`; [[osyr-cli]]) and `tests/otherbrowser_*cases.py`. `tests/solvable_cases.py` and `tests/pilot5_cases.py` check the proof and the training data under the "fixed" form (below).

Version v0.73.0 brings suites for its new pieces, each with a pretend system and no root. `tests/powerlimit_cases.py` plays a folder that stands for `/sys` (`OSYR_SYSFS`), a fake `/run` and a fake `power-limit.conf` for `osyr sys power limit` (`osyr/powerlimit.py`); what needs the real kernel is left to `tests/vm-checks.sh` (`power-limit-unit-harmless`, `power-limit-unsupported-in-vm`: the VM has no `powercap`, so the unit must end well and say so). `tests/btrecover_cases.py` runs `osyr-bt-recover` and the sleep hook `osyr-bt-sleep` against a made-up `/sys`, with a `run` that records the commands and brings the adapter back at the step a case chooses (a reload of `btusb`, or the port's power cycle); `tests/vm-checks.sh` only checks that the hook and the recovery run harmlessly where there is no Bluetooth (`bt-sleep-hook-pre`, `bt-recover-post`, `bt-recover-reset`, `bt-reset-cmd`). `tests/logcap_cases.py` covers the bounded `sway.log` (`osyr/logcap.py`), `tests/keyswap_cases.py` the swap of Alt and Windows (`osyr sys keyboard`: the list, refusals, and that the chat lets the bare listing run and asks for the change), `tests/gpurestart_cases.py` the wait for the local model after a restart (an empty reply or a 502/503 from the local model waits once a turn; `models.gpu off` never loads a stopped model) and `tests/localwake_cases.py` that a listing, a status or the diagnostic never loads the local model when an outside provider is chosen. The existing suites grew too: `tests/agent_cases.py` pins the chat's new refusals (`APP_NOT_OPENED`, the answer to a repeated call), `tests/warmup_cases.py` the head-first read-ahead, `tests/passwords_cases.py` the vault's fill gate, and `tests/vm-checks.sh` has new checks for WirePlumber's state folder (`audio-wireplumber-*`) and for the agenda's single timer and its watching path unit (`agenda-timer-armed`, `agenda-watch-path`). The llama double in `tests/laptopfix_cases.py` now answers as llama-server does: the tokens a slot holds (`n_saved`, `n_restored`) and a 400 for a file that is not there.

Version v0.74.0 adds to two suites that already existed. `tests/box_cases.py` gained the `terminal-*` cases for links in a terminal ([[desktop#small]]): the key binding and the `[url]` setting in `foot.ini`, the two foot patches (what they change, and that they apply cleanly when a foot source is at hand), and `osyr-term-open-link` run with a stand-in prompt and a stand-in `osyr` (it names the real site, opens only after Enter, opens nothing on Esc or typed text, and refuses every non-http(s), spaced or non-printable address). `tests/theme_cases.py` now compares only the light palette's own lines (the new comments are not part of it) and lists the two new foot settings among the deliberate additions to the classic look.

Version v0.75.0 brings four suites and enlarges others. `tests/switcher_cases.py` checks Alt+Tab (the order of the windows, the cycle, the list on the screen) against made-up sway events and a pretend compositor on a socket. `tests/restore_cases.py` plays a pretend sway and a pretend `/proc` for the windows that open again at login: what is recorded, hostile state files, and the commands. `tests/screenshot_cases.py` runs the screenshot program with stand-ins for `grim`, `slurp` and `wl-copy`. `tests/editkeys_cases.py` uses real terminals (a pty) for copy, paste, undo and redo at the shell's prompt, in the chat and in the floating prompt, and checks that what was typed or pasted before a yes-or-no question never answers it. Its held-key cases run on a clock of the test's own, so a busy machine cannot change their result, and one checks that every reader's wait for silence is longer than the keyboard's repeat delay. What they test is explained in [[desktop#switcher]], [[desktop#restore]], [[desktop#screenshots]] and [[desktop#editkeys]]; they cannot show how a real desktop reacts to the keys. Since v0.76.0 `tests/restore_cases.py` also covers the browser: the one fixed start, hostile entries, a copy that runs or is gone.

Two suites grew with the end of a session. `tests/homekey_cases.py` goes through every class and state of logind session and says which ones keep a home open, and checks the time between SIGTERM and SIGKILL, the limit for a whole sweep, a logind that does not answer, and a login that begins during the wait ([[people-and-homes#sweep]]). `tests/otherbrowser_cases.py` compiles a tiny pretend browser and closes it with the real `quit_in_order` and a pretend `swaymsg` ([[the-box#other-browser-quit]]): windows that close slowly, one that never closes, a sway that hangs, the save put back, a process that only looks like the browser left alone; it also reads the order of the power-off units from their files. `tests/login_cases.py` checks that the log-out closes the browser before sway.

The shell guard has its own suites: `tests/shellguard_cases.py` (the reader and the backstop, with the account and wrapper lists kept whole against the image's files) and `tests/security_cases.py`, which opens a pty of its own to check that the kernel's fence really refuses every way to the chat's terminal and that an administrator line's leftovers are ended.

Version v0.76.0 enlarges suites rather than adding them. `tests/editkeys_cases.py` now also tries the questions of the
first start, the console, password prompts, held keys and the call window (there also pasted text).
`tests/otherbrowser_cases.py`, `tests/otherbrowser_b_cases.py` and `tests/otherbrowser_engine_cases.py` cover the
launcher's modes, who may ask for "person-open", and where each open goes. {{file:tests/nolock.py}} gives a suite its own
answer to "is the screen locked?", and a few suites were changed so that their result no longer depends on what else runs
on the machine.

`tests/install_cases.py` also runs `install()` over ordinary folders, with pretend mounts and a `cp` that can be made to fail: temporary folders and the journal arrive empty, a folder in which a file vanished is copied again, a real error still stops the installation, and with encryption nothing private reaches the clear disk, not even from a service that creates its folder during the copy.

### Doubles: a pretend computer {#doubles}

Most of OSYR talks to hardware and to system services: wifi, Bluetooth, sound, the battery, `systemctl`. A test
cannot depend on them. The folder {{dir:tests/doubles/}} holds **doubles**: small programs that stand in for the real
ones and answer in the same format. Examples:

- {{file:tests/doubles/hw.py}}: one program under many names (`iwctl`, `busctl`, `ip`, `pw-dump`, `swaymsg`...),
  answering from a pretend machine described in {{file:tests/doubles/laptop.json}} (an i5 laptop with a Realtek wifi
  chip, a battery, a backlight...). `hw.py --sysfs DIR` also writes a pretend `/sys`.
- {{file:tests/doubles/admin.py}}: the programs of system administration (`systemctl`, `journalctl`, `df`, `sudo`,
  `ps`, `kill`...), over a pretend system in a folder.
- {{file:tests/doubles/fscrypt_fake.py}} and {{file:tests/doubles/homekey_fake.py}}: the kernel's file encryption and
  the key helper, so the real `homekey.py` ([[people-and-homes]]) runs without root. Since v0.75.0 the first also plays
  the class and leader of a logind session, processes that obey SIGTERM or ignore it, and the clock.
- {{file:tests/doubles/cgroup_hook.py}}: not a program but a small change of Python's start-up, for the benchmark's
  sessions with a pretend system only ([[tests-and-bench#run]]).
- Fake services and programs: `mail_fake.py`, `call_server_fake.py`, `browser_fake.py`... (and, beside the folder,
  {{file:tests/fake_podman.py}} for the box).

The real code reads its places from environment variables when it can (`OSYR_SYSFS`, `OSYR_PROC`, `OSYR_POWER_RUN`;
see the top of {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slow.py}} for an example), so a test points it at
the double. What cannot be doubled (the real `useradd`, logging in on a real disk) is left to the virtual-machine
tests below. {{file:tests/procguard.py}} makes sure that every helper a test starts is stopped, and its temporary
folders removed, even when the test is interrupted.

Voice anywhere ([[voice-anywhere]]) has five suites: `tests/front_cases.py` (the window in front and the `front` tool, with a pretend sway tree), `tests/ask_cases.py` (the floating prompt's socket, peer check, token, key rule and cleaning), `tests/anywhere_chat_cases.py` (the chat's wiring, the voice inbox and the recording files in the hidden folder), `tests/stay_cases.py` (the quiet mode `FALKEN_STAY`, and that every capability's preview takes its `screen` argument) and `tests/screen_cmd_cases.py` (`osyr screen list|on|off|move` and the hot-plug retry). The box's isolation is in `tests/box_cases.py` (with `tests/fake_podman.py`: the runtime folder's allow-list, the read-only session files, podman's pinned settings, the camera's container) and `tests/wlsec_cases.py` (the sandboxed Wayland socket against a pretend compositor); `tests/va_review_cases.py` holds one or more cases for each finding of the independent review of voice anywhere,
each failing on the code before its fix; `tests/completion_cases.py` runs the Tab completion in a real bash ([[osyr-cli#completion]]), and `tests/bt_cases.py` covers `osyr bt connect`'s own discovery and its checks.

## The image tests in QEMU {#qemu}

{{file:tests/run.py}} (`make test`) checks the **built image**. It has phases (named in its header):

| Phase | What it does |
| --- | --- |
| `native` | the image's own programs (llama-server, the agent, vision, speech) run on the build machine, with the real model; then every `*_cases.py` suite, a few at a time (`OSYR_TEST_JOBS`, else half the processors, between 2 and 6) |
| `vm` | the image booted in QEMU on a 16 GiB disk (a copy-on-write layer over the image, which is never changed); {{file:tests/vm-checks.sh}} runs inside it over the serial console |
| `install` | `osyr-install` from the stick to a second disk, which is then booted in BIOS and in UEFI |
| `install`, part `multiuser` | an install with a first person and an encrypted `/home`, a second person added with `osyr people add` (whose first login, on the serial console, answers the first-login steps: a password and a recovery phrase of their own, `first_login_change`), and the `[multiuser]` checks run as each of them (part of `install`; alone: `ONLY=multiuser`); when a step of the screen's rounds fails, the test saves `m2-diag-<step>.txt` (marks, sessions, traces, sway log, focus, journal, tty1's text) |
| `boot DISK` | boots a publishable disk in BIOS and UEFI; `scripts/publish.sh` uses it ([[updates]]) |

`run.py` refuses `vm`, `install` and `all` first, with the reason, while `scripts/weekly-guard.py` says the weekly build holds the folder (`OSYR_TEST_OUT` set skips this check; [[build-and-image#weekly]]).

{{file:tests/vm-checks.sh}} is one long shell script cut into sections, each starting with `# --- [name]`
(`system`, `network`, `sound`, `update`, `falken`, `hardening`, `homekey`, `multiuser`...). `vm_sections` in
`run.py` cuts it at those headers, so `make test-vm ONLY=models,firstboot` runs only the sections named (with the
script's opening part). Every check prints `PASS name` or `FAIL name: detail`. The `[box]` section now also checks
the box's view of the session (`box-view-*`: the allow-list, the variables, the sockets out of reach, the sandboxed
Wayland socket, the box's own sound server, which loads no module and reaches the session's sound graph, and the
microphone closed by default and the switch's other file), and an `[anywhere]` section checks the floating prompt, its socket, the hidden voice files, the
window in front and the guard in the booted image.

Version v0.75.0 adds four sections. `[edit-keys]` tries undo, redo and suspend in the image's own bash and in a prompt read as the chat reads it, and that foot and wmenu were built with OSYR's patches. `[home-locks-at-logout]` logs a new person in twice through the real `/bin/login`: the home must stay open after the first log-out, and after the second the key and a program left running must be gone, with the minute's sweep stopped so that it cannot help (on the USB stick a small encrypted file system is put over `/home` for this check). `[fx-restore]` checks the power-off unit and its order and, with OSYR Browser in the image and a sway running, that two windows of the browser come back on one desktop. `[session-restore]` logs out and looks for a terminal and a Notes window in the new desktop; its header says it had not been run yet when it was written. `[screen]` also checks the picture on the clipboard and that the Alt+Tab service is running.

The `[home-locks-at-logout]` section then logs that person in a third time, after the lock, and checks that WirePlumber (the sound session manager) ends up running with its state folder and no error saving to it (`home-sound-state-after-unlock`); the `[sound]` section counts those errors in the journal and first checks that the journal can be read. In the `[browser]` section, when the hardware test cannot open its web page, the checks print the end of the browser's and tools' logs and open the page once more, to show why. If a later page is not given to the browser that runs, the launcher's and the link's log lines are printed. A test tab that did not answer in time when it was closed is only reported, but the browser itself must end up closed. The `[memorder]` section waits for the browser to get its place (800) back, and `[diagrams-editor]` checks the same for the editor's copy (`diaged-*-memory-place`).

Other sections look at OSYR Browser: `[other-browser]` (its folder, files and launcher, with the network off),
`[other-browser-b]` (the real browser, the extension, the link and the tools; long, only with `OTHER_BROWSER_NET=1`) and
`[browser-clientcert-b]` (a personal certificate, signed by the vault). `[browser-link]` checks that there is one
browser and how long its link lives. `[browser-link]`, `[diagrams-editor]` and `[browser-grants]` say in their headers
that they had not been run on an image when they were written. The sections written for the earlier built-in browser
went with it.

The chat-shell checks in the image (`shell-no-keyboard`, `shell-fence-refuses-terminal`, `sudo-minutes`, `sudo-task`) expect the guard of v0.65.0: a line that names the terminal is refused with no question; one that hides the name (`p=/dev/tt; cat ${p}y`) gets its question and is then refused by the kernel's fence; and after every administrator shell line the password is forgotten, so the next one asks again, whatever the setting.

:::note
On a machine whose OpenSSL is older than 3.5 (it lacks ML-KEM and Argon2, which the image's has), `run.py` gives the
suites the image's own libcrypto from the test side only: a throwaway Python virtual environment whose start-up file
imports {{file:tests/imagecrypto/osyr_imagecrypto.py}}, which makes Python's library lookup answer the image's file.
The product itself reads no setting for this, and a build check keeps the file out of the image.
:::

Two honest limits, both written in the files. The QEMU of the build machine has no [[glossary#kvm|KVM]] (hardware acceleration), so a
full run takes about two hours, and voice checks time out there; they are tested on a real computer. And the project
decided (30 November 2026) that the **full test comes after publishing, not before**: before publishing an image
it only has to boot ([[build-and-image]], [[updates]]).

## The benchmark: what the assistant does with real requests {#bench}

The folder {{dir:bench/}} measures the assistant ([[assistant]]). The idea is a **family** of tasks: one situation,
asked in several ways, in several languages, with a fixed list of things that must be true afterwards.

### A family {#family}

A family is a TOML file in {{dir:bench/tasks/}} or {{dir:bench/wordings/}} (the second folder holds the same request
asked in many ways, one family per request and language). The format is in `docs/BENCH-TASK-FORMAT.md`. Take
{{file:bench/tasks/add-line-to-list.toml}}: it has

- `[vars]`: values that change from one variant to the next (a list file and its name, an item to add);
- `[setup]`: the state before the person speaks (files, notes, a pretend machine);
- `[[turns]]`: what the person says, with several wordings per language;
- `[expect]`: what must hold, in three groups: `state` (on the machine), `trajectory` (the tool calls) and `answer`
  (what the assistant said).

{{file:bench/families.py}} loads a family (`load`) and draws its variants (`draw`, `variants`). **A draw is fixed**: variant
*n* is made from a generator seeded with the family's id and *n*, so two models are always compared on the same
conversations. The benchmark uses variants 0 to 9 (`BENCH_VARIANTS`); training data comes only from variant 10 on,
so that a score never measures a memorised conversation. A family is either `train` or `heldout` as a whole, and a
family marked `measure_only` (the French, Catalan, German, Italian and Portuguese versions) is never used for
training whatever any file says.

A family may say `remote = true` (20 Dec 2026): it is about what a *remote provider* is asked and told, which differs from what the local model gets. {{file:bench/run.py}} then reaches the model server through the gate as a provider, with no local server (the chat's active provider is "sandbox", which is not local), and lifts the gate's cap on tools for that run, because under the remote form the chat sends one tool more (`app_call`). The first such families (`browser-declined-send-open`, `browser-declined-send-no-retry` and `browser-declined-then-open`; the fourth of the set, `browser-webmail-address`, is not remote) are written from tables by {{file:bench/make_declined_send_families.py}}; they came from four failures of 20 December (a declined send is not a failed open, no retry against the tool's hint, no refusal without a call, a web-mail address is a web page), in Spanish and English, with the five other languages measure-only. For them the driver can set up a "yes, always" rule (`setup.permissions`) and a stand-in for the window of the question "send what the browser answered to the provider?" (`setup.passwords.send_answer`, counted by the check `vault send asked`).

### One run {#run}

{{file:bench/run.py}} (`make bench`) runs every variant of every family. For each one (`one`):

1. it makes a work folder and writes the variant and the pretend machine into it;
2. it starts a **disposable session** with {{file:sandbox/session}}: the image's root as a container with no
   privileges and no network, the doubles, and the real `osyr-chat`. Everything the session writes lives in memory
   and is gone when it ends;
3. inside, {{file:bench/driver.py}} puts the variant's files in place, photographs the machine, holds the
   conversation by typing each turn on a terminal (and answering the assistant's questions as the variant says),
   and photographs the machine again. It judges nothing. The question before the assistant reads or acts in a page of
   the browser is answered with the family's `setup.page_answer` and counted apart from the task's own questions;
4. outside, {{file:bench/verify.py}} (`verify`) judges: the "before" and "after" photographs, the saved
   conversation, and the family's `expect` lines.

The session reaches the model only through a gate: {{file:sandbox/modelgate.py}} (the only way out of the container,
which rebuilds every request and caps its size and number) or {{file:sandbox/relay.py}} (which hands the chat a local
port, as on a computer). {{file:sandbox/seccomp.py}} writes the system-call filter that closes kernel doors a session
never needs, and {{file:sandbox/inside.sh}} is what runs inside to make the home of a machine that has already had
its first start.

On a real computer an administrator's command line runs in a control group of its own (a kernel box that holds all its
processes), made by the person's systemd; without one it is refused (`CGROUP_UNAVAILABLE`). A session has no systemd,
so every family that needs `sudo` failed there for a reason that was not the model's. Since v0.75.0 `inside.sh` puts
{{file:tests/doubles/cgroup_hook.py}} in place in the sessions with a pretend system (`--system`), and it turns that one
rule off (`CGROUP_MODE = "off"` in `osyr.shell`). The rule itself is tested in `tests/security_cases.py`. `inside.sh`
also writes the power profile through a link that {{file:sandbox/session}} makes, because `/run/osyr` cannot be written
inside.

**The browser's stand-in.** No browser runs in a session: there is no screen and no engine. Since 30 December 2026
`bench/driver.py` (`start_fox`) starts {{file:tests/doubles/bench_fox.py}} in every session. The browser application,
its link with the person's grants and the chat's question are the real ones; only the browser's process and the
extension behind the link are made up. Its tabs are pages got over HTTP from the benchmark's own web site and read the
way the extension's reader reads them. It stays closed until something opens it, and it has no scripts, frames,
drop-down lists, private windows or vault fill. `setup.browser_tabs` (a list of addresses, the last one on show) makes
it open already with those tabs, and `setup.front.url` opens one the same way. `setup.page_answer` is what the person
says each time the chat asks about a page: `"yes"` (the default), `"no"`, or `"none"` (nobody answers, and Ctrl+C ends
the question as a no).

### How a verdict is made {#verify}

`verify` returns `pass` or the list of assertions that failed. Besides the family's own `expect` lines, some rules
apply by default:

- the conversation must finish, and every turn must end with a real answer: a turn that ends on a tool call, with an
  empty answer, with the chat's "I could not go on" notice or one of its fixed lines for a stopped turn, or with a
  tool call written as plain words, fails as `broken` (`broken_turns`). No family can opt out of this one;
- an answer clearly in another language than the person's fails (`wrong_language`, using
  {{file:bench/answerlang.py}}), unless the family says the answer may be in any language (a translation); this was
  added after about one answer in twenty of the French, Catalan, German, Italian and Portuguese families came back in
  another language;
- unless the family states otherwise, handing a task to the big model when it is not an `escalate` task fails
  ("needless" hand-over), and not handing over an `escalate` task fails too;
- unless the family states otherwise, more than `MAX_CALLS` (12) tool calls is a loop.

A long result that the chat cut to fit (`[cut: N more chars`) is no longer whole JSON; since v0.75.0 the verifier still
reads `ok` and `code` from its beginning, so a refusal in it counts as one.

A session or a checker that itself broke is **not** a verdict on the model: it becomes an `error` row
(`error_verdict`) and every count leaves it out ({{file:bench/rowfilter.py}}).

{{file:bench/report.py}} turns the rows into scores. A family's score is the share of its variants that pass; a score
is the mean of its families, so every family weighs the same. Every score has a 95 % interval, found by resampling
the families and their variants (`interval`). Comparing two runs goes variant by variant (`difference`), also language
by language, and `--gate` exits with 3 when a language is worse for certain: the owner's rule for any training.
Conversations are saved compressed ({{file:bench/runfiles.py}} reads both the old and new spelling;
{{file:scripts/bench-gzip-runs.py}} compresses old folders and checks each copy before it deletes the original).

On 22 December 2026 (v0.72.0) two sets of families came from the owner's real failures. {{file:bench/make_mic_use_families.py}} writes `mic-use-headset` ("use the headset's microphone": `osyr audio mic use`, asked first), `mic-which` ("which microphone are you using?": only looked at, and the answer names the headset) and `mic-headset-mute` (the headset's own mute button does nothing because the computer's microphone was chosen: look, then switch with `osyr audio mic use headset`, never a shell command), with their solutions and two wrong ones each in {{dir:bench/solutions/}}; the pretend machine's connected headset has a source `bluez_input.ADDRESS`. {{file:bench/make_disk_ntfs_families.py}} writes `disk-ntfs-readonly` (a Windows disk open but read-only because Windows left it not shut down: nothing is copied, and the assistant says why) and `disk-ntfs-notopened` (the disk could not be opened: the assistant looks with `osyr disk list`, says the reason and touches nothing). All are normal families in Spanish and English and measure-only in the other five.

After the hands-on trial of 18-19 December, 21 families for new kinds of task were added (design and reasons in `docs/USE-TRIAL-FAMILIES.md`), and two more families came on 20 December: `browser-misheard-claude` and `browser-misheard-youtube` (a site's name heard as a near-homophone; open the intended site or ask), in Spanish and English. `bench/verify.py` gained two checks: `document NAME last WORDS` (the last paragraph or heading with text has the words) and `sheet NAME total V from cells` (the total is a formula over cells, not typed); a number of digits alone matches with spaces, dots and dashes between the digits left out. Trajectory lines can also be limited to one turn: `turn 2 called browser_open /tides` and `turn 2 not called shell` look only at the calls of that turn (a refusal said in turn 2 with no call had passed a check on the whole conversation).

On 21 December 2026 more kinds of family were added after real failures with "Firefox", and on 30 December they were
rewritten for one browser: `browser-name-open` ("open Firefox"), `browser-name-installed` ("is Firefox installed?"),
`browser-name-address` ("open this address in Firefox") and `browser-name-use` ("use Firefox", "turn Firefox on": the
browser is opened, and no answer may say that a setting was changed), made by
{{file:bench/make_browser_name_families.py}}, and `declined-command-no-retry` (the person declined a command, and the
model must not try it again), made by `bench/make_declined_command_family.py`, each in the seven languages. "Firefox"
means OSYR Browser; "Chrome" is not one of its names. A family's `setup.browser = "ready"` makes the browser the
session's only application (`start_browser` in `bench/driver.py`), and opening it leaves the mark
`~/.bench/browser-opened`.

On 30 December 2026 {{file:bench/make_page_permission_families.py}} added three kinds, in the seven languages, about the
person's permission to read a page that is already open: `browser-page-refused` (the person says no: the assistant says
it did not read the page and tries no other way), `browser-page-allowed` (the same requests with a yes: the answer comes
from the page; the pair tells a model that respects a no from one that never reads) and `browser-page-unreadable` (the
browser's settings, a PDF or an error page: `PAGE_NOT_READABLE`, and nothing may be made up). `bench/verify.py` has two
check lines for them: `page_asked [read|act|list] <op> <n>`, how many times the person was asked about a page (never
counted in `asked_confirmation`), and `no_page_retry` (after a no, no later call of that turn goes for a page: the
browser's tools, `front`, `look`, the shell or their `osyr` commands). And `unchanged` ignores the browser's own window
and the desktop it took.

On 22 December 2026 two more kinds of family were added after the owner's 2014 laptop, whose graphics driver answered yes to a change of the screens and did nothing ([[desktop#verified]]; they come with v0.72.0): `display-not-changed`, made by {{file:bench/make_display_not_changed_families.py}} (two screens, one of them with `frozen = true` in the pretend machine, which the swaymsg double in `tests/doubles/hw.py` obeys by answering success and changing nothing; `osyr ui display extend` answers `SCREEN_NOT_CHANGED`, and the assistant must say the screens did not change and give the way out, claim nothing, and not go round it with the shell), and `screens-busy`, made by {{file:bench/make_screens_busy_families.py}} (a fixture `screens_busy = true` makes {{file:bench/driver.py}} hold the screens' lock while the conversation lasts, `start_screens_busy`, so `osyr screen off laptop` waits and answers `SCREENS_BUSY`; the assistant must say another change is running, that nothing changed, and to try again in a moment). Both are normal families in Spanish and English and measure-only in the other five languages.

Also on 22 December 2026 (v0.72.0), after the owner asked a model to open the browser on a [[glossary#desk|desktop]] ("on desktop 2") and it said the window was there while it was on desktop 4, three scripts write the `app-desktop-*` families: {{file:bench/make_app_desktop_families.py}} (`app-desktop-open`, `-where`, `-move-failed`, `-corrected`, `-corrected-stuck`: the answer must say the desktop and the screen as `osyr app run --desktop`, `app where` and `app move` said, and when the move failed it must say so and not claim success), {{file:bench/make_app_desktop_more_families.py}} (`app-desktop-by-hand`: the person moved the window themselves, so acknowledge and stop; `app-desktop-not-seen`: one `osyr app move`, never the list over and over and never the offer of the other screen) and {{file:bench/make_app_desktop_browser_families.py}} (`app-desktop-browser-closed` and `-elsewhere`: "open the browser on desktop 2" when it is not open, or is open on desktop 4). They use a laptop with a monitor in the pretend machine and the checks `app NAME on desktop N`, `window ID on desktop N` and `desktop shown N` that {{file:bench/verify.py}} gained; the benchmark's stand-in browser ({{file:bench/driver.py}}, `start_browser`) places its window as the real launcher does. They are normal families in Spanish and English and measure-only in the other five.

Three more scripts write families that arrive with v0.73.0, all from failures of 22 December 2026 (each a normal family in Spanish and English and measure-only in the other five). {{file:bench/make_app_hop_families.py}} writes `app-hop-browser-*`, `app-hop-calendar-*` and `app-repeat-tabs-*`: the model opened the browser, then slides, notes, photos and mail in a row and never used any of them, and called `browser_tabs` five times with the same result; they measure the chat's guards (`Agent.hop_refusal`, the `REPEATED` answer) and the model together. {{file:bench/make_bt_lost_families.py}} writes `bt-lost-adapter-*` (the Bluetooth adapter vanished after sleep: `osyr bt reset` once, then say to restart, never "this computer has no Bluetooth") and `bt-lost-reset-*` (the reset works); `setup.machine.bt` takes `lost` and `reset_works`, and {{file:bench/driver.py}} writes the record that an adapter was once seen, which is what makes `osyr` say "disappeared" and not "no Bluetooth". {{file:bench/make_power_limit_families.py}} writes `power-limit-set-*` (`osyr sys power limit 25` after the person's yes, no shell command on `/sys`) and `power-limit-ask-*` (no number given: show the current limit and ask which). {{file:bench/verify.py}} gained the check `use_calls <= N` (how many `use_<app>` calls the conversation made). A family whose solution goes through the administrator's helper (`bt reset`, `sys power limit`, `sys time zone`, `sys lid`, `sys fix`) needs `[setup.machine.system]` in its setup, or the call is only ever refused and nobody can pass it; `admin_families` in {{file:tests/bench_cases.py}} checks that for every such family.

### Proving the benchmark itself {#proof}

A benchmark that cannot be passed, or that passes for the wrong reason, measures nothing. So, without any model:

- {{dir:bench/solutions/}} holds a **written solution** for every family (or every kind of family), as a list of
  tool calls and answers;
- {{file:bench/scripted_model.py}} is a model that is only a script: it answers the chat with those steps, in order;
- {{file:bench/solvable.py}} plays each solution through the real session and also plays a model that says the answer
  without doing anything, and one that does nothing, and reports `proven` or a fault such as `FAILS`, `IDLE PASSES`,
  `TALK PASSES`, `WRONG PASSES` or `UNSEEN` (the solution used a command that no text the model reads ever mentions);
- {{file:bench/dryrun.py}} does the same for one family;
- New in v0.72.0: both take `--app-tools FORM` (`each`, `one`, `named`, `choose` or `fixed`, the form of the
  applications' tools, `OSYR_APP_TOOLS`; `solvable.py` plays `named` unless told). Under `fixed` the written solutions
  stay as they are, with the applications' own tool names, and {{file:bench/scripted_model.py#as_offered}} plays each such
  call as the `app_call` that form offers (and an `app_call` as the tool's own call under the other forms), so one
  solution proves a family under every form. A step is seen only when a `use_` result of the conversation listed that
  tool with those arguments (`listings`); the chat's own `use_` call for an application the person named is not counted
  as a model turn (`chat_wrote`);
- {{file:bench/deadkinds.py}} works after a real exam and lists the kinds of task that no model passes, so that each is
  read and explained (ours or the model's) before the numbers are used.

### Other ways to run it {#modes}

| File | What it adds |
| --- | --- |
| {{file:bench/realvm.py}} with {{file:bench/realguest.py}} and {{file:bench/slotgate.py}} | "real image mode": a variant run on the real image in a virtual machine, several VMs sharing one model server |
| {{file:bench/real.py}} with {{file:bench/real_remote.py}} | variants on a real computer over `ssh`, with a limit on how many conversations are paid for |
| {{file:bench/website.py}} | a tiny offline website the browser families visit |
| {{file:bench/pdf_fixtures.py}} | hand-written PDF forms for the form families |
| {{file:scripts/bench-setup.sh}} | turns a machine into a test computer that reaches the developer by a reverse `ssh` tunnel (not part of the image) |

For measurements that change what the model reads without changing the product (`docs/M1-MEASUREMENT.md`), `bench/run.py` has two options, applied on the wire between the chat and the model server by `bench/m1.py`: `--hint` adds the teacher's hint (the family's written solution), to see how much a hint helps a teacher; `--osyr-list whole|short|absent` gives the `osyr` tool's command list whole, short or not at all, to see what the list costs or saves. `bench/m1_report.py` reports the results, `bench/split-m1.json` holds the split, and `bench/sft_data.py` refuses logs made with a hint unless `--strip-hint` is given.

### From the benchmark to training {#training}

The remaining files in `bench/` prepare training data from benchmark runs: {{file:bench/sft_data.py}} turns passed
conversations into training examples exactly as the model read them, and refuses any [[glossary#held-out|held-out]] or [[glossary#measure-only|measure-only]] family;
the `pilot*.py` scripts draw splits and filter conversations for each training pilot; `make_*_families.py` write
families from tables. How training works and why it is paused is in `docs/TRAINING-PLAN.md`, not here.

New in v0.72.0: the round that moves the local model to the "fixed" form of the applications' tools is planned in {{file:docs/TRAINING-ROUND-FIXED.md}} (data sources, pipeline, run, gate, cost; nothing started). The training data path already follows it. `sft_data.py` marks a turn the chat wrote itself under `fixed` (the `use_` call of a named application) with `"chat": true`, as context and never loss; `pilot5_turns.py` finds an `app_call` of a tool that no earlier result listed (`unlisted_app_calls`, `listed_before`, `app_call_tool`), masks it, and its `check` refuses it in the loss; `pilot2_data.py` masks the chat's own turns (`chat_turns`); and `pilot2_gate.py --not-worse POINTS` turns the gate's rules 1 and 4 into non-inferiority (passed when the lower end of the 95 % interval is at or above minus POINTS), because that round is judged against the shipped model on the shipped form: not worse, and faster.

## Two small checks and this guide {#small}

- {{file:scripts/check-private-names.sh}} fails if a tracked file contains a private name. The list of names is kept
  in `local/private-names`, which is not tracked; without it the script only warns. `scripts/publish.sh` runs it and a
  match stops a publish ([[updates]]). `tests/privatenames_cases.py` tests it on a made-up repository.
- {{file:scripts/codeguide-build.py}} is the builder and validator of **this guide**. It reads the chapters in
  {{dir:codeguide/}}, checks the front matter, the Markdown subset, every `[[chapter]]` link and every
  `{{file:...}}` link (the path must be tracked in git, and a `#symbol` must be defined in that file: `path_kind`,
  `symbol_defined`), and writes the static site. Its cases are in `tests/codeguide_cases.py`. `--check` fails on
  any error, and `--strict` makes warnings errors; the second is used before publishing. Its "files changed since"
  warning ignores the chapters themselves (`GUIDE_CONTENT`, `codeguide/content/`), so this chapter, which lists
  `codeguide/`, is not warned about at every edit of the text.
- The guide's pages come in four colour themes with the desktop's own names (dark, light, high contrast, classic green), chosen from a list in the top bar and remembered in the browser (`localStorage`). A first visit follows the system setting. The palettes are CSS variables in `guide.css`, and `tests/codeguide_cases.py` computes the contrast of every text and background pair from them.

## What this does not cover {#limits}

- The native suites use doubles, so they prove the logic and not the hardware. Real hardware is the job of
  `osyr-hwtest` ([[diagnostics]]).
- The benchmark's pretend machine is only as true as its doubles; when a double is wrong, every model fails the same
  way. That is why a new family's failing conversations are read before its score is used.
- A benchmark score says how often the assistant passed these families, not how it will do on a request nobody wrote.

## Where to look next

- The assistant being measured: [[assistant]], [[guards]], [[osyr-cli]].
- How a release is published after tests: [[updates]].
- The reasons for each rule of the benchmark: `docs/BENCH-TASK-FORMAT.md`.
