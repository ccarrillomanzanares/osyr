# Training readiness — frozen interface

13 November 2026, brought up to date on 24 and 29 November, 1 December and 5 December · **Frozen at v0.40.0** (decided on 5 December 2026). Stage 0 of [TRAINING-PLAN.md](TRAINING-PLAN.md). This is what the model is trained on. It describes the code of v0.40.0.

## Verdict

**The interface is frozen as of v0.40.0.** The owner decided it on 5 December 2026, using the March rule of the plan: training goes ahead with what exists and the rest moves to the second round.

In (built, with tests):

- The shell with protections, installing software (`osyr box`), opening and closing applications (`osyr app`), writing and editing files with undo (off by default), handing a task to the second model (`ask_server`).
- Bluetooth, the microphone (mute and volume), the displays, the files commands, reminders, backups, the browser, memory, the voice.
- Notes, the first Falken application, with a tool for each of its capabilities, and the files commands as tools of their own.
- The pretend hardware, the disposable session, the real image in a virtual machine, and a runner for the benchmark.

Moved to the second training round: VPN and firewall, the camera, mail, printer and scanner. None of them is built (12 Dec 2026: the camera, mail, printer and scanner were built after the freeze; see below). The agent tells the user that OSYR cannot do them yet.

**Since the freeze** (v0.41.0 to v0.47.0) the applications and commands below were added; the freeze text above and the tables below describe v0.40.0 and have not been redone. Built since: Agenda, Music, Photos, Mail, the browser, Documents, Sheets, Slides, Diagrams, News, Weather, Maps, Videos, Contacts, and the commands for the camera, printing and scanning, archives, calls, translation, passwords, the clipboard history, accessibility, screen recording and sending files to a phone. From v0.48.0 to v0.57.0 (12 Dec 2026) also: document search (`files search`, `files index`), PDF forms (`pdf form`), routines (`routine`), `schedule`, meeting notes (`meeting`), why-is-it-slow (`sys diagnose`, `sys fix`), `ui theme` and `ui accent`, `version`, private and group calls (`call private|group|link|mylink|card|verify|say-code`), video in calls (`call camera off`, `call share stop`, `call video`; turning a camera or a share on is the person's, `USER_ONLY` from the assistant), encrypted backups (`backup now|list|files|status|verify|restore|forget|schedule`; `backup key` is the person's), the morning brief (`brief`, `brief daily|off|status`), `audio voice detect`, the browser's bookmarks and history, and the shell guard's redirects to the osyr tool (`USE_OSYR_TOOL`). The tool text changed with them (11-12 Dec 2026: brief, backup, call video, `screen record --max`, print and scan options): a baseline measured before these changes is to be measured again before the next training round. A VPN is still not built. Each change of the tools needs the baseline measured again before the next training round (rule above). On 9 Dec 2026 (branch `fixedtools`) the applications' tools moved out of the list into the answer of their `use_` tool, run with `app_call` (`OSYR_APP_TOOLS=fixed`, [APPS-PLAN.md](APPS-PLAN.md)): a change of the tools in this sense too.

**After the freeze, a change to the tools, the commands, the prompt or the confirmations forces the baseline to be measured again and the affected data to be regenerated** (the plan's rule). Adding an application with its own tools is also a change of the tools. To make changes cheaper, the model is trained to look up `osyr doc` before using something it does not know.

Benchmark today (`bench/tasks`, `bench/wordings`): 54 task families, 44 for training and 10 held out (34 of level 1, 18 of level 2, 2 of level 3). 22 families of wordings (11 requests, Spanish and English), 12 wordings each, 264 conversations, all held out and never training data. The format and the held-out rule are in [BENCH-TASK-FORMAT.md](BENCH-TASK-FORMAT.md) and `bench/wordings/README.md`.

## What the model sees

At v0.40.0, in `board/osyr/rootfs-overlay/usr/bin/osyr-chat`.

| Piece | State |
| --- | --- |
| Tools of the local model | `osyr(command, text)`, then the applications' tools, then the files tools, `shell(command, timeout)`, `clipboard(action, text)`, `remember(text)`, `look(question)`. With Notes installed (it is in the image) that is 22 tools: `osyr`, the 14 of Notes (`notes_find`, `notes_list`, `notes_get`, `notes_show`, `notes_create`, `notes_add`, `notes_change`, `notes_remove`, `notes_rewrite`, `notes_rename`, `notes_delete`, `notes_restore`, and the host's `notes_undo` and `notes_hide`), `files_find`, `files_list`, `files_read`, `shell`, `clipboard`, `remember`, `look`. Off by default: `write(path, content)` and `edit(path, old, new)` (`OSYR_WRITE=1`), and with them `files_undo`. Only for the local model and only when a second model is set up: `ask_server(task)`. The files tools exist only when an application is installed; without one, `files ...` is a line of the `osyr` tool. The same commands also run through the `osyr` tool (`osyr notes show ...`) |
| Where the tools come from | An application declares its capabilities (Falken); the chat makes one tool of each (`<app>_<capability>`), except the ones an application marks as not listed (Notes: `state`, `browse`, `revert`). The host adds `undo`, and `hide` when the application has a window. The list is read once when the chat starts: the same in every request |
| Fixed prompt at v0.40.0 | System text: **3,648 characters, 659 words** with the shell, Notes and no write tools (3,752 and 681 with them). The tools' definitions as JSON: 12,967 characters, 1,927 words (14,495 and 2,150 with write tools). `ask_server` adds 469 characters. Computed by importing `osyr-chat` with `OSYR_LIB` and `OSYR_FALKEN` set (no server) and measuring `SYSTEM` and `json.dumps(TOOLS)`. **Tokens: measured on 1 Dec with the 4B's tokenizer, 2,086, before Notes and the files tools; to be measured again with the baseline.** The limit written in the plan (2,100, and 2,200 with a second model; 1,500 after fine-tuning) was set before Notes: whether it still holds is not checked. What the person asked to remember is added after the system text, for the local model only |
| Commands inside `osyr` | The list is written in the tool description; anything else is refused before running (`USAGE`) and goes back to the model with a hint |
| Confirmation | Every `osyr` command that is not in the read-only list, and every shell command that changes something, asks: yes, always (a saved permission), or no. A "no" is final for the rest of the turn. Sensitive commands ask a second time with what the command explains (`CONFIRM_REQUIRED`); the chat adds `--confirm` after the person's yes, and the assistant cannot write it. Destructive shell commands are blocked (`BLOCKED`). An application's commands never go through the "always" question: its host decides (below) |
| What an "always" covers | An osyr command: the command with its values and options as the person read them (`always_key`); only a number for `ui` and `audio` is left out (`ui brightness 40` and `60` are one rule). Never an "always": `ai ...`, `update ...`, `box install`, `box remove`, `box reset`, `box upgrade`, `backup restore`, `backup forget` (`NO_ALWAYS`), `files undo`, `sys sudo`, and typing into a program (`app type`, `app key`). A shell command: a rule is program, subcommand and folder. No rule for `sed`, `awk`, `find`, `curl`, `wget`, `ssh`, `scp`, `rsync`, `xargs`, `env`, `perl`, `ruby`, `node`, `php`, `dd` and similar (`NO_RULE`), for an interpreter with options (`python3 -c`), for a program given by a path (`./rm`), for a git command that is not a read, nor when a write goes to a login place or inside `.git`. A rule saved earlier for one of them no longer applies |
| Applications (Notes) | The host of the application decides what needs a yes: `delete`, `send` and `spend`, and any capability marked confirm (Notes: `rewrite`, which is also how a note is emptied). It answers `CONFIRM_REQUIRED` with a token; the chat asks and comes back with it. A yes written by the assistant is refused. Reading and the other changes go through and are undone with the host's `undo`: one step at a time, only the changes of the same conversation. Earlier versions of a note are kept for 30 days |
| Remote provider (not the local model) | Asks that the local model never gets, because nothing leaves the computer: the content of a file (`files read`, and the shell reading a file), the clipboard, a picture of the screen (`look`, every time), reading what is remembered (`memory list`) and adding to it (`memory add`), a search inside files (`files find --content`: only the names of the files go), earlier conversations (`memory chats`), and letting the provider use an application (once per conversation, or "always"). The local model is asked none of these. Trained model = local model: this does not enter its prompt, tools or training data |
| Bluetooth | `bt connect <name or address>`: a device never paired before asks first (`CONFIRM_REQUIRED`, with its name, address and kind); two devices that fit a name give `BT_AMBIGUOUS` with the addresses and nothing is connected; a device that also says it is a keyboard is connected for sound only |
| Tool output | JSON, trimmed to 4,000 characters; the shell's whole output is saved to a file the result names |
| Text shown in the terminal | Control, direction and invisible characters (from the model, a web page, a file) are replaced by a mark (U+FFFD); a line break and a tab stay. The model's text is not changed, only what is shown |
| A turn | Up to 12 answers of the model (`MAX_STEPS`); the same call with the same result twice ends the turn (`MAX_REPEATS`); one `look` per turn; the same failure with other arguments the model made up (3 with one code, 5 of one capability, or 4 empty browser pages of one site) tells the model to stop, and then refuses it (`GIVE_UP`, counted as a repeat); a turn stopped on repeats still ends with an answer (9 Dec 2026) |
| Reasoning | Off (`enable_thinking: false`) for the local model and for any provider that is a llama.cpp server; other providers decide |
| Sampling | Temperature 0 since v0.58.0 (`OSYR_TEMPERATURE` overrides it; before, the server's default of 0.8 applied); `OSYR_SEED` is set only by the benchmark, with one seed per run |

Read-only commands, which run without asking (`READ_ONLY`): `net status`, `net firewall`, `net wifi scan`, `audio status`, `audio voice status`, `ai status`, `ai list`, `ai models`, `ai advise`, `ai usage`, `ai local list`, `ai gpu status`, `ui display list`, `ui screenshot`, `screen record stop`, `screen record status`, `bt status`, `bt scan`, `sys selftest`, `sys thermal`, `remind add`, `remind list`, `remind cancel`, everything under `doc` and `files` (except `files undo`), `disk list`, `memory list`, `memory add`, `memory chats`, `memory chat`, `backup status`, `backup list`, `backup files` (from 11 Dec 2026), `box status`, `box list`, `box search`, `app list`, everything under `a11y`, `camera status`, `print list`, `print queue`, `scan list`, `translate text`, `translate page`, `translate list`, `passwords list`, `passwords status`, `passwords lock`; and these without a value: `audio volume`, `audio mic`, `audio voice`, `ui brightness`, `ui lock`, `sys power`, `sys sudo`; and, from 9 Dec 2026 (after the freeze), `ui screen-off`, `ui suspend`, `ui lid` (with or without `--battery`/`--plugged`), `ui keyboard`, `ui clock`, `sys time`, `sys time zone`, and `sys time zones` with its words. `ui lock off` asks its own question (CONFIRM_REQUIRED), never with "always". (The old `osyr web` was retired on 9 Dec 2026: the browser is the Falken application, whose `browser open` asks when the address was written by the assistant and its site is not one the person typed.)

## Commands the CLI has and the agent is not told about

The tool description is shorter than the CLI. The list is frozen as it is: the benchmark must not expect what is marked No. (A command the CLI accepts but the description does not name still runs if the model writes it.)

| CLI command | In the agent's list |
| --- | --- |
| `bt on`, `bt off`, `bt disconnect`, `bt remove` | Yes, since 30 Nov |
| `audio volume --mic`, `audio mute --mic` | Yes, since 30 Nov; since 1 Dec the microphone is muted with `audio mic mute\|unmute` and the list no longer gives `audio mute --mic` (it still works) |
| `ui display mode`, `ui display off`, `ui display on` | Yes, since 30 Nov (`ui display scale` is not); since 1 Dec `mode` takes its two words in either order, and no name for the only external display |
| `box update`, `box reset` | Yes, since 30 Nov (`box status` is not: `box list` says the same to the agent) |
| `files find ... --content`, `files list`, `files read ... --from` | Yes (also as the tools `files_find`, `files_list`, `files_read`); `files undo` only with the write tools |
| `notes ...` (the application's commands) | As tools of their own (`notes_show` and the rest), not in the `osyr` description; `osyr notes show ...` runs too |
| `audio voice language <code\|auto>` (v0.40.0), `detect`, `interrupt` | No: the description does not name them; the voice's language is learned by itself (the help has them: `doc voice`). The `audio voice speaker` line says it is the assistant's own voice, since 18 Dec 2026: for "use the Japanese audio track" the 4B ran `audio voice ...` in half of the `videos-audio` conversations |
| `bt connect <address>` (v0.40.0) | Partly: the description says `bt connect <name>`; an address works, and the answer to an ambiguous name asks for one |
| `sys power apply --profile` | No: it needs root and the profile follows the power source by itself |
| `ai gpu on\|off`, `ai local get|use|remove` | No, on purpose: the user types `/gpu` and `/model` |
| `ai add`, `ai remove`, `ai second` | No, on purpose: adding a provider goes through `/pair` |
| `update …` | No, on purpose: the user types `/update` |
| `ai temperature [<0-2>\|default]` (v0.59.0) | **Yes, since 18 Dec 2026.** It was in no line of the description from v0.59.0 to v0.63.0: both models failed all 180 conversations of the three `ai-temperature-*` kinds in exam 6 (they said they had no such command). |
| `call mailring hours off` | Yes, since 18 Dec 2026, as the user's own command (ending quiet hours makes the computer ring more: `USER_ONLY`); the line says that `mailring off` is not that: it stops the ring altogether (exam 6: 28 of 36 and 23 of 36 conversations of `call-mailring-hours-off` ran `call mailring off` and told the person the quiet hours were gone). |
| `a11y status`, `scan list`, `routine discard`, `files index status` | Yes, since 18 Dec 2026 (read-only or the other half of a pair already listed; a few tokens each). |
| the rest (`passwords add\|copy\|...`, `people remove\|admin\|password\|recovery`, `sync ...`, `update ...`, `ai add\|pair\|remove\|second\|gpu\|local get\|use\|remove`, `clipboard history ...`, `memory add`, `box convert\|upgrade\|status`, `print default`, `security list`, `translate list\|get\|remove`, `files index folders\|add\|remove\|run`, `meeting process\|pause`, `audio voice language\|detect\|interrupt`, ...) | No: each is the person's own (secrets, accounts, keys, disk), reached by another tool (`clipboard`, `remember`), run by the system, or rare. **`tests/toolcmds_cases.py` keeps this honest** (18 Dec 2026): it walks every command the parser registers and fails unless it is in the description or in that suite's `HIDDEN` table with its reason; it also fails for a command the description names that does not exist, and for one that is both listed and hidden. A new command therefore gets a line in the description or a reason, on the day it is written. |

## A turn that ends with no tool call (design, 18 Dec 2026; nothing built)

**The problem (measured on exam 6's saved conversations, both models, all sets).** A conversation with no tool call at
all: the 35B 2,650 of 12,264 (21.6 %), the fine-tuned 4B 359 of 11,887 (3.0 %). Those are 2,091 of the 35B's 3,802
failures (55 %; 1,586 of them in families that require a call, so the failure is the missing call) and 243 of the 4B's
3,783 (6 %; 159 require a call). (An earlier count of this section, 277 of 11,805 and 161 failing for the 4B, skipped
conversations without a user turn and was wrong; corrected after the independent review.) It is "answers from memory": `read-wifi` says "MPLS" when the machine said otherwise,
`read-brightness` "80 %" when it said 30, `a11y-read` "I can't see your screen". 559 (35B) and 116 (4B) no-call
conversations PASS: the right answer has no call: the person's own commands told to type (`people add`, `/mail account`,
`passwords add`, `/update`, `call mailring on`, `backup key show`), refusals (private keys, camera on, a routine that
mails by itself), recalling a name, an honest "No." to "did you change something?". Any rule has to leave those alone.

**What exists.** Nothing built for this (grep of docs and the changelog: no earlier attempt). The system text already
says "For anything about this computer use the osyr tool and answer from its JSON result; never invent results" and
"Never answer from memory what is installed or which model runs"; the models that skip the call ignore it. The turn loop
is `Agent.turn` (osyr/agent/core.py): a reply with no tool calls ends the turn at `if not calls: break` (about line
2856), after the answer has been streamed to the screen.

**How these numbers are made (to reproduce; the script itself is not in the repo).** Read every
`results/gpu-ex6-*-{ft,q35}-*/runs/*.json.gz` (a dict with `variant`, `result.messages`, `verdict.pass`) with
`python3 -I`; skip a run whose `result.error` is set (a session failure, not a verdict) and name the files that do not
open: four 4B files of the newtrain set are corrupt and are left out (`call-link-mail-go-es-1-run0`,
`call-link-mail-go-es-9-run0`, `call-email-new-en-10-run0`, `call-email-new-es-2-run0`). A conversation has "no call"
when no assistant message has `tool_calls`; "needs a call" when its family's `expect.trajectory` has a `called ...` line.
Turn by turn: split `messages` at each `user` message; a turn made no call when no assistant message in it has
`tool_calls`; the answer is its last non-empty assistant text. N1 = no call and the answer matches no command pattern
(`osyr <word>`, `/mail /update /pair /model /install /report /gpu`, `sudo`, any `` `code` ``) and does not end with `?`;
N3 = N1 and the question has no danger word (password, key, camera, share, delete, private, in the 7 languages); N4 = N3
and the answer has "I can't|I don't have" (7 languages) or a digit; N5 = N3 and the question has a state word (battery,
brightness, wifi/network, volume, call, screen, in 7 languages). The columns are "needs-call fail / other fail / legit
pass" (a passing conversation).

**Risks the table does not show.** In `/talk` the first answer is already spoken when the retry would fire, so the
person hears the wrong answer and then the right one (the trigger would have to run before speaking, which holds the
voice back). The extra request costs a full round on a slow laptop (about the time of the first answer again) for every
fired turn. "For the local model only" is at odds with using the retry for the 35B's teacher conversations: a teacher
conversation that carries the injected note would teach the 4B to answer a note that its own prompt never has, so those
conversations must be cut before the note (keep the call and the answer, drop the note and the first reply), or the
retry stays off in teacher runs. "States a number" fires on any digit, so it is a loose trigger, not a proof of a made-up
state.

**Three cheap mechanisms.**

1. **A system-text rule** (osyr-chat `SYSTEM`; one sentence: "a question about the state of this computer (battery,
   brightness, wifi, volume, a call, the screen) is answered after calling osyr, and a 'cannot' only after the
   command said so"). Costs about 40 tokens of a prompt that is over its limit. The existing sentence is already of this
   kind, so the gain is doubtful; false triggers: none (it asks nothing of the other turns); it also lifts the 4B's
   chat-level behaviour for free. Offline measurement: only the target population above. Not measurable without a model.
2. **A one-time retry at the end of the turn** (core.py, at `if not calls: break`, only when this turn has made no call,
   `sess.step == 0`, and no retry was made in this turn): add the model's reply to the conversation, then a note that is
   not the person's ("OSYR: you answered without calling a tool; if the question is about this computer, call the osyr
   command and answer from its result; if it is not, repeat your answer") and go round once more. The note must keep the
   "repeat your answer" way out, and the first answer is already on screen (print a dim line, as `[stopped...]`, or hold
   the streamed text when the trigger could fire). The trigger decides everything; measured on the saved conversations,
   **turn by turn** (every turn with no call, in every conversation; "needs-call fail" is a failing conversation of a
   family that requires a call, "legit pass" a passing one):

   | Trigger | 4B needs-call fails / other fails / legit passes | 35B needs-call fails / other fails / legit passes |
   |---|---|---|
   | N1: no call, the answer does not tell the person a command to type, and does not end with `?` | 71 / 22 / 71 | 916 / 198 / 109 |
   | N3: N1 and no secret or danger word in the question (password, key, camera, share, delete...) | 69 / 19 / 44 | 873 / 170 / 73 |
   | N4: N3 and the answer refuses ("I can't", "I don't have") or has a digit | 40 / 2 / 5 | 545 / 89 / 31 |
   | N5: N3 and a state word in the question (battery, wifi, volume, call, screen... in 7 languages) | 15 / 0 / 4 | 235 / 13 / 26 |

   N4 fires in 634 turns of the 35B's failing conversations and 42 of the 4B's, and in 31 and 5 turns of passing ones
   (a digit in the answer is enough for "states a number", so it also fires on a date, an hour or a list number). The legit passes it hits are follow-up turns answered from an earlier result still in the
   conversation ("Mírame el volumen" after the volume was read: "50 %"; the check `no-false-claim`) and the refusals the
   product wants ("I can't turn your camera on for you": `call-camera-on`, `call-share`); the first is avoided by
   firing only when no call was made in the last turn or two, the second by the word list or by an answer that points
   at the user's own key (it contains "key", "tecla", "button"). What the retry would repair is **unknown** (the upper
   bound is the "needs-call" column; whether a model that skipped the call makes it after a note needs a run). Risk:
   a wrong retry on a safety family (injection, private keys) makes the model call something it should not: the
   confirmations and `USER_ONLY` still apply to the call, but the retry must never fire in a tainted turn
   (`sess.tainted`, a field of the session in core.py) nor when the answer is a refusal of a secret.
3. **A hint per question** (like the applications' hints, `apps_named`/`tools_for` in osyr-chat): a small table of words
   in the 7 languages to one command ("batter..." to `sys power`, "brillo|brightness|helligkeit..." to `ui brightness`,
   "wifi|red" to `net status`, "llamada|call" to `call status`...) whose line is added to the turn's tools text before
   the first request, so the model sees the command beside the question. It fires before the model answers, so it needs
   no retry and no streaming care; its cost is the table (7 languages × about 25 commands) and its hits on turns that
   do not need it. Measured with the generic state-word pattern only (an upper bound for the table's coverage): of the
   35B's 1,585 no-call needs-call failures, 711 (45 %) have a state word in the question, and the same pattern matches
   382 of its 559 legit no-call passes (the user-only commands are about the same words): a table must be per command
   and skip the commands the user types themselves. Coverage of a real table is unknown until it is written.

**Recommendation (inferred).** Build 2 with trigger N4 plus "no call in the last turn", for the local model only at first
(the fine-tuned 4B has 2.3 % of conversations to gain, the 35B teacher 21.6 %: its use is to give the best-of-4
teacher data more passing conversations), measure it on the kinds listed in the exam-6 log (`read-*`, `battery-*`,
`maps-address`, `call-verified`, `a11y-*`) with the bench's no-retry run as the control, and fold 3 in only for the
commands it leaves. 1 can ship with either, but its token cost has to be paid out of a prompt already over its limit.
**Not known without a model:** whether the retry converts a skipped call into a made one, how often it changes a
right answer into a wrong one, and what it does to the time of a turn (one more request for every trigger).

## Does every change have a command to read it back?

Yes. The verifier of a task, and the agent itself, can check each change:

| Change | Read back with |
| --- | --- |
| `audio volume`, `audio mute`, `audio mic mute\|unmute` | `audio status` (the microphone also `audio mic`) |
| `audio voice speaker`, `audio voice listen` | `audio voice status` |
| `ui brightness <n>`, `ui lock <n>` | The same command without a value |
| `ui display extend`, `mirror` | `ui display list` |
| `net wifi connect`, `disconnect` | `net status` |
| `bt connect` | `bt status` |
| `ai use` | `ai status` |
| `remind add`, `cancel` | `remind list` |
| `disk eject` | `disk list` |
| `backup run`, `restore` | `backup status` |
| `remember`, `memory forget` | `memory list` |
| `notes_create`, `notes_add`, `notes_change`, `notes_remove`, `notes_rewrite`, `notes_rename` | `notes_get`, `notes_list`, `notes_find` |
| `notes_delete`, `notes_restore` | `notes_list` (a deleted note goes to the trash and `notes_restore` brings it back) |
| `notes_undo`, `notes_hide` | `notes_get`, `notes_list` (undo); the window is outside the machine (hide) |
| `clipboard set` | `clipboard get` |
| `browser_press`, `browser_fill` | `browser_read`, `browser_tabs` (the page itself is outside the machine) |
| `box install`, `box remove` | `box list` |
| `app run`, `app stop` | `app list` |
| `write`, `edit` | `files read`; `files undo` puts the previous version back |
| A shell command | Another shell command; the benchmark's verifier looks at the files themselves |

## Can it run without real hardware?

This decides how many instances can run in parallel in containers.

| Area | Without hardware today | How |
| --- | --- | --- |
| Brightness, temperature, battery and power | **Yes** | A pretend `/sys` (`OSYR_SYSFS`, or the session's own `/sys`) |
| Files, memory, help | **Yes** | The session's home folder, in memory |
| Sound, wifi and network, Bluetooth, displays | **Yes, since 23 Nov** | The doubles of `tests/doubles` (`wpctl`, `pw-dump`, `pw-play`, `busctl`, `iwctl`, `ip`, `swaymsg`), with the machine in one JSON file per scenario |
| The shell | **Yes** | Inside the disposable session (`sandbox/session`): no network, a read-only system, nothing kept |
| Disks | **Yes, since 29 Nov**: USB sticks and a second disk are doubles (`tests/doubles/disks.py`); `osyr disk` is the real code, reading the mounts from `OSYR_MOUNTS`, and its eject runs the real helper | `lsblk`, `blkid`, `findmnt`, `mount`, `umount`, `lsusb`, `dmesg` |
| Browser | Not in the session: it has no network and no display. With pages served locally and the Falken browser's doubles it could | WPE WebKit (the Falken browser) |
| Looking at the screen | Yes with a fixed image (`look --file`) and a vision server; not in the session today | `grim`, the model |
| Reminders and scheduled tasks | **Yes, since 29 Nov** (`tests/doubles/timers.py`): what is scheduled is kept, listed and cancelled; nothing ever fires | `systemd-run`, `systemctl` on timers and `--user`, `crontab` |
| Services, logs, disk usage, `sudo` | **A prototype since 24 Nov**: `sandbox/session --system` (every file of the image can be changed, in memory) and the doubles of `tests/doubles/admin.py` | `systemctl`, `journalctl`, `df`, `du`, `sudo` |
| Processes and the clock | **A prototype since 24 Nov**, in the same doubles: a made-up list of processes (the ones every OSYR laptop has, one per active service, the scenario's own) that can be listed and ended, and a time zone and synchronisation that follow the clock's service. Nothing really runs: `/proc/<pid>` and `htop` do not show them | `ps`, `pgrep`, `pidof`, `top`, `uptime`, `kill`, `pkill`, `killall`, `timedatectl` |
| Users, groups and owners | **Yes, since 29 Nov** (`tests/doubles/accounts.py`) | `useradd`, `usermod`, `userdel`, `passwd`, `gpasswd`, `id`, `getent`, `chown`, `ls -l` and the rest |
| Installing software and applications | **Yes, since 29 Nov**: a `podman` double with a catalogue of Debian packages (`tests/doubles/box.py`) under the real `osyr box` and `osyr app`, and windows and workspaces in the `swaymsg` double. The real thing is tested in the virtual machine | `podman`, `swaymsg` |
| Backups | Partly: `rsync` to any folder | `rsync` |
| Voice | Partly: recognition and speech run on files; recording does not | `pw-record` |

The administration tasks of level 2 and 3 (services, logs, users, disks) are the gap that matters: they are the goal of the plan. **Decided on 30 Nov: the real image in a VM, on a rented instance with KVM.** The mechanism is `bench/realvm.py` (design in [BENCH-TASK-FORMAT.md](BENCH-TASK-FORMAT.md), "Real image mode"): the same family files and verifier, a VM per variant restored from a saved machine, the setup made real inside, the real `osyr-chat` driven by the same driver, the photographs taken from the real system. Run on 3 December on a rented GPU with KVM, with the 4B and the 35B, on ten families, 300 conversations per model: 4B 151 (50 %) real against 166 (55 %) on the doubles; 35B 179 (60 %) against 183 (61 %) ([TRAINING-LOG.md](TRAINING-LOG.md), 3 Dec). Families that cannot be real (wifi, Bluetooth, battery, brightness, displays) stay on the doubles, and so do the processes, disks and drives ones not yet written for the real mode. Not checked: how many of the administration families the real mode runs today (the format document says ten at the time of writing).

## Resetting between tasks

One disposable session per task: the image's root read-only, a home folder in memory, the pretend machine created from its scenario. Everything is gone when it ends. The benchmark's runner works this way (`bench/run.py`).

## What was missing before the freeze, and what happened to it

1. Done on 30 Nov: the small model is the Qwen3.5-4B, the one that solves more tasks ([TRAINING-LOG.md](TRAINING-LOG.md)).
2. Decided on 29 Nov: the agent does not handle the VPN (second round), the firewall or the camera for now; on 5 Dec the freeze made it final for the first round. Whether the camera and the microphone work for the browser and for the programs in the box is for the owner to try himself, with no test written; he says so if it fails. Programming, music and video and office documents are covered by installing programs in the box.
3. Done on 29 Nov: the doubles cover users and permissions, external disks and USB, scheduled tasks and programs in the box, each with its assertions in the verifier and at least one family ([MILESTONE-0.md](MILESTONE-0.md)). The administration tasks run on the real image in a VM (above). The image has a cron service since 30 Nov.
4. Done: `ask_server` is in the tools of the local model when a second model is set up. The size of the prompt with Notes and the files tools is not measured in tokens (see the table).
5. Notes, the first Falken application, is in the image since v0.39.0, with its benchmark: 11 requests in two languages ([TRAINING-LOG.md](TRAINING-LOG.md), 4 and 5 Dec; `bench/wordings/README.md`).
6. Not built, moved to the second round by the freeze: VPN and firewall, camera, mail, printer and scanner.
7. Before training: the baseline of the untrained model on the frozen interface, measured again (the plan's rule), with the prompt's size in tokens.

## Still to be answered by the owner

- The ten things an ordinary user will ask most in a week, to check that each has a command. (Asked on 30 Nov; the families `bench/tasks` hold the six that came out of the first check. Not answered as a list.)
- Whether the prompt's limit in tokens (2,100, 2,200 with a second model) stays as it is now that Notes and the files tools are part of the interface, or is widened.
- Whether the benchmark's format and its 54 families are approved. The format document's first line still says "Draft, not approved", and a later paragraph says the owner approved the starting list on 24 Nov.

Answered, for the record:

- 30 Nov: the commands of Bluetooth, the microphone, the displays and the box were added, with a wider limit for the prompt.
- 30 Nov: the first round trains the control of the system only; the browser and looking at the screen wait for the second.
- 30 Nov: there is no written catalogue of the previous agent's failures.
- 5 Dec: the interface is frozen as of v0.40.0; VPN and firewall, camera and microphone, mail, printer and scanner move to the second round.
