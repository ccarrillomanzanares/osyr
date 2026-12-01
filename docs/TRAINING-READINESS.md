# Training readiness — inventory

13 November 2026, brought up to date on 24 and 29 November and 1 December · **Partial.** Stage 0 of [TRAINING-PLAN.md](TRAINING-PLAN.md). This is the part the repository can answer by itself, at the code of 24 November (after v0.33.0). It becomes the frozen description of the interface when stage 0 ends.

## Verdict today

The "first priority" features of the plan are all built: the shell with protections, installing software (`osyr box`), opening and closing applications (`osyr app`), writing and editing files with undo (off by default), and handing a task to the second model (`ask_server`). The pretend hardware and the disposable session exist, and so does a runner for the benchmark. OSYR is **not yet ready to freeze**: two of the "then" features (VPN and firewall, camera and microphone) are not built, the administration tasks only have a prototype to run on, and the benchmark's format and families wait for approval.

## What the model sees

| Piece | State |
| --- | --- |
| Tools | `osyr(command)`, `shell(command, timeout)`, `clipboard(action, text)`, `remember(text)`, `look(question)`. Off by default: `write(path, content)` and `edit(path, old, new)` (`OSYR_WRITE=1`). Only for the local model and only when a second model is set up: `ask_server(task)` |
| Fixed prompt, measured on 1 Dec with the 4B's tokenizer | **2,086 tokens** with the shell, with `ai usage` added on 1 Dec and two phrases shortened to make room (2,084 before, the same day: 2,083 after the commands of 30 Nov, 2,010 before them, counted the same way). With `ask_server` offered, 113 more: 2,199 (2,197 before). The limit is 2,100, and 2,200 on machines with a second model, since 30 Nov (it was 2,000 and 2,150); 1,500 after the fine-tuning |
| Commands inside `osyr` | The list is written in the tool description; anything else is refused before running (`USAGE`) and goes back to the model with a hint |
| Confirmation | Every `osyr` command that is not in the read-only list, and every shell command that changes something, asks: yes, always (a saved permission), or no. A "no" is final for the rest of the turn. Sensitive commands ask a second time with what the command explains (`CONFIRM_REQUIRED`). Destructive shell commands are blocked (`BLOCKED`) |
| Tool output | JSON, trimmed to 4,000 characters; the shell's whole output is saved to a file the result names |
| A turn | Up to 12 answers of the model; the same call with the same result is not answered twice; one `look` per turn |
| Reasoning | Off (`enable_thinking: false`) for the local model and for any provider that is a llama.cpp server; other providers decide |
| Sampling | The server's defaults, unless `OSYR_TEMPERATURE` and `OSYR_SEED` are set: the benchmark sets temperature 0 and one seed per run |

## Commands the CLI has and the agent is not told about

The tool description is shorter than the CLI. If these should be usable by the agent, they have to be in the description before the freeze; if not, the benchmark must not expect them.

| CLI command | In the agent's list |
| --- | --- |
| `bt on`, `bt off`, `bt disconnect`, `bt remove` | Yes, since 30 Nov |
| `audio volume --mic`, `audio mute --mic` | Yes, since 30 Nov; since 1 Dec the microphone is muted with `audio mic mute\|unmute` and the list no longer gives `audio mute --mic` (it still works) |
| `ui display mode`, `ui display off`, `ui display on` | Yes, since 30 Nov (`ui display scale` is not); since 1 Dec `mode` takes its two words in either order, and no name for the only external display |
| `box update`, `box reset` | Yes, since 30 Nov (`box status` is not: `box list` says the same to the agent) |
| `sys power apply --profile` | No: it needs root and the profile follows the power source by itself |
| `ai gpu on|off`, `ai local get|use|remove` | No, on purpose: the user types `/gpu` and `/model` |
| `ai add`, `ai remove`, `ai second` | No, on purpose: adding a provider goes through `/pair` |
| `update …` | No, on purpose: the user types `/update` |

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
| `clipboard set` | `clipboard get` |
| `web click`, `web fill` | `web read`, `web status` (the page itself is outside the machine) |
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
| Browser | Not in the session: it has no network and no display. With a headless browser and pages served locally it could | WebDriver |
| Looking at the screen | Yes with a fixed image (`look --file`) and a vision server; not in the session today | `grim`, the model |
| Reminders and scheduled tasks | **Yes, since 29 Nov** (`tests/doubles/timers.py`): what is scheduled is kept, listed and cancelled; nothing ever fires | `systemd-run`, `systemctl` on timers and `--user`, `crontab` |
| Services, logs, disk usage, `sudo` | **A prototype since 24 Nov**: `sandbox/session --system` (every file of the image can be changed, in memory) and the doubles of `tests/doubles/admin.py` | `systemctl`, `journalctl`, `df`, `du`, `sudo` |
| Processes and the clock | **A prototype since 24 Nov**, in the same doubles: a made-up list of processes (the ones every OSYR laptop has, one per active service, the scenario's own) that can be listed and ended, and a time zone and synchronisation that follow the clock's service. Nothing really runs: `/proc/<pid>` and `htop` do not show them | `ps`, `pgrep`, `pidof`, `top`, `uptime`, `kill`, `pkill`, `killall`, `timedatectl` |
| Users, groups and owners | **Yes, since 29 Nov** (`tests/doubles/accounts.py`) | `useradd`, `usermod`, `userdel`, `passwd`, `gpasswd`, `id`, `getent`, `chown`, `ls -l` and the rest |
| Installing software and applications | **Yes, since 29 Nov**: a `podman` double with a catalogue of Debian packages (`tests/doubles/box.py`) under the real `osyr box` and `osyr app`, and windows and workspaces in the `swaymsg` double. The real thing is tested in the virtual machine | `podman`, `swaymsg` |
| Backups | Partly: `rsync` to any folder | `rsync` |
| Voice | Partly: recognition and speech run on files; recording does not | `pw-record` |

The administration tasks of level 2 and 3 (services, logs, users, disks) are the gap that matters: they are the goal of the plan. Two ways: doubles for `systemctl`, `journalctl`, `df` and the rest, which is cheap and runs hundreds at once but is only as real as the doubles; or the real image in a virtual machine per task, which is faithful and slow without KVM on the VPS. The prototype of 24 Nov is the first way, and its first two families already separate (30 % and 60 % with the untrained 4B, against 90 % at level 1). **Decided by Carlos on 30 Nov: the second way, the real image in a VM, on a rented instance with KVM.** Since 1 Dec the mechanism exists (`bench/realvm.py`, design in [BENCH-TASK-FORMAT.md](BENCH-TASK-FORMAT.md), "Real image mode"): the same family files and verifier, a VM per variant restored from a saved machine in 2 s, the setup made real inside, the real `osyr-chat` driven by the same driver, the photographs taken from the real system. Proved on the VPS without KVM with a scripted model on two families (five runs: the right commands pass, the wrong ones fail on the expected lines, about 70 s each). Of the sixteen admin families, nine can be run by it today (services, users, the timer); processes, disks and drives are designed and not written; `no-internet-service-stopped` stays on the doubles (its wifi; decided by Carlos on 1 Dec), and `runaway-process` runs as written once an image is built with OSYR's programs under their own names (decided the same day; on the image of 1 Dec the chat's process is called `python3`). Not tried: KVM, a real model, several VMs at once. Wifi, Bluetooth, battery, brightness and displays stay on the doubles.

## Resetting between tasks

One disposable session per task: the image's root read-only, a home folder in memory, the pretend machine created from its scenario. Everything is gone when it ends. The benchmark's runner works this way (`bench/run.py`).

## Missing before the freeze

1. Done on 30 Nov: the small model is the Qwen3.5-4B, the one that solves more tasks ([TRAINING-LOG.md](TRAINING-LOG.md)).
2. Decided on 29 Nov: the agent does not handle the VPN (second round), the firewall, the camera or the microphone for now. What is left of this point is to check that the camera and the microphone work for the browser and for the programs in the box, as in any other system: Carlos tries it himself, with no test written for it, and says so if it fails; it is repaired then. Programming, music and video and office documents are covered by installing programs in the box.
3. Done on 29 Nov: the doubles cover users and permissions, external disks and USB, scheduled tasks and programs in the box, each with its assertions in the verifier and at least one family ([MILESTONE-0.md](MILESTONE-0.md)). The tasks run on the doubles on the VPS; decided on 30 Nov: the administration ones run on the real image in a VM instead (mechanism proved on 1 Dec, see above). One decision came out of it: the image had `crontab` and no cron; since 30 Nov OSYR has a cron service and the doubles follow.
4. Done on 29 Nov by decision: the limit is 2,150 tokens on machines with a second model, so `ask_server` fits.
5. An image built with all of this, and its tests in the virtual machine.
6. The decisions below.

## Still to be answered by Carlos

- Answered on 30 Nov: the commands of Bluetooth, the microphone, the displays and the box were added, with a wider limit for the prompt, to be kept if the 4B does not score lower.
- Answered on 30 Nov: the first round trains the control of the system only; the browser and looking at the screen wait for the second.
- The ten things an ordinary user will ask most in a week, to check that each has a command.
- Answered on 30 Nov: there is no written catalogue of the previous agent's failures.
