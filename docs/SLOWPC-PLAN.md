# "Why is my laptop slow?" — plan and decisions (10 Dec 2026, branch `slowpc`)

The pieces existed apart (processes, services, disks, `thermal.py`, `power.py`, memory, the box, the journal), with
no single path from "va lento" to a fix. Now: **`osyr sys diagnose`** (read-only, a few seconds) ranks the likely
causes with their evidence and proposes fixes; **`osyr sys fix ...`** does one of them after the person's yes;
**`osyr sys fix undo`** takes back the last one that can be taken back. Code: `osyr/slow.py`.

## What the diagnosis reads

| Part | From | Cause it can give |
|---|---|---|
| Processes (CPU, memory, friendly names) | `ps -eo ... --sort=-pcpu`, then `/proc/PID/stat` sampled for 1 s (what each uses *now*; ps gives the average since it started) | `runaway-program` (one of the user's, closable), `busy-system-program` (not the user's: advice only), `many-programs` |
| Processor busy and disk wait | `/proc/stat` over the same second | `disk-busy` (iowait ≥ 25 %; with a spinning disk, "an SSD would help") |
| Memory and swap (zram included) | `/proc/meminfo`, `/proc/pressure/memory`, `/proc/vmstat` swap pages a second | `memory-full` (available < 10 %, or swap ≥ 50 % with < 20 % available, or PSI avg10 ≥ 20) |
| Disks | `df -P -k / ~` | `disk-full` (≥ 95 % used, or < 1 GB free and ≥ 80 % used) |
| Temperature, throttling, fan | `thermal.status()`, hwmon `fan*_input` | `too-hot` (≥ 90 °C, or throttled, ≥ 80 °C and under 70 % speed) |
| Power | `power.on_ac()`, the profile in `/run/osyr/power.json`, the battery | `power-saver-on` (saver while plugged in), `on-battery` |
| Services | `systemctl [--user] list-units --type=service --all`, `show -p NRestarts` | `service-loop` (auto-restart, or ≥ 3 restarts), `service-failed` |
| The AI model | `llama-server`'s command line (`-t`, `-tb`), memory and CPU; physical cores from /sys | `model-threads` (more threads than physical cores) |
| Browser tabs | WebKit/Chromium/Firefox tab processes | `browser-tabs` (≥ 8, or > 2 GB) |
| Journal | `journalctl -p err --since -1h` | `log-errors` (≥ 30, evidence only); a failing service's last line as evidence |
| Background jobs | `osyr-update-check.service`, `osyr-sync.service`, copy/indexer/box processes | `background-jobs` |

A part that cannot be read is listed in `skipped` and leaves a `step_fail` line in tools.log; the rest goes on.
The result stays under the 4,000 characters the model is shown (5 causes, 4 lines of evidence each).

## Fixes

| `osyr sys fix` | How | Undo |
|---|---|---|
| `close <pid> [--force]` | `kill -TERM` (then `-KILL` with `--force`, asked again), checked gone | no: the person opens it again |
| `stop-service <name> --user` | `systemctl --user stop`. A system service answers `NEEDS_ROOT` with the shell command (`sudo systemctl stop`, which asks the password and the yes) | `systemctl --user start` |
| `clear-cache` | empties `~/.cache` | no (programs make it again) |
| `power-saver on\|off` | settings helper `power battery\|auto` → `osyr sys power apply --profile ... --force` | the other one |
| `model-threads <n\|default>` | settings helper `llama-threads N` → `/etc/osyr/llama-threads.conf` (`CAP_THREADS=N`, read by `osyr-llama` after everything else: a cap for both `-t` and `-tb`), reload when idle (`systemd-run --on-active=20 osyr sys power llama-restart`, which waits while it answers) | the value before |
| `pause-background` | settings helper `background pause` (stops `osyr-update-check.timer` and its service until the next start) and `systemctl --user stop osyr-sync.timer` | `background resume` and the sync timer started |

Every fix answers `CONFIRM_REQUIRED` with its question in the person's language (es, en, ca, fr, de, it, pt, from
`LANG`) and a token; the chat asks it (`("sys", "fix")` is in `UNASKED`, so there is no second "Run ...?" and never
an "always"). `sys diagnose` is in `READ_ONLY`. The fixes done are in `~/.local/state/osyr/fixes.json` (last 20).

## Never closed, never stopped (deny-list)

- **Processes** (`slow.closable`): pid ≤ 2 and kernel threads; anything not the person's own (root's, a service
  account's, another user's); `NEVER_CLOSE` names (systemd and its daemons, dbus, sway and its helpers, Xwayland,
  foot, login/getty/seatd/greetd, pipewire, wireplumber, iwd, wpa_supplicant, bluetoothd, sshd, crond, udev,
  polkit, sudo/su, bwrap, **llama-server**); every name starting `osyr` (the chat, the bar, OSYR's helpers),
  `systemd`, `kworker`, `ksoftirqd`, `kswapd`, `migration`, `rcu_`, `irq/`, `watchdog`; interactive shells; and the
  chain of processes the command runs under. Refused with `NEVER_CLOSED` and a hint not to try another way.
- **Services** (`NEVER_STOP`): `systemd-*`, `dbus*`, `iwd`, `wpa_supplicant`, `bluetooth`, `pipewire*`,
  `wireplumber`, `sway*`, `osyr-llama` (its threads are lowered instead), `osyr-firewall`, `osyr-call`,
  `osyr-boot-ok`, `osyr-zram`, `osyr-power`, `getty@*`, `seatd`, `greetd`, `polkit`, `sshd`, `crond`, `udev*`,
  `user@*`. Never proposed, and refused with `NEVER_STOPPED`.
- The kernel itself refuses the rest: the person's commands run as the person.

## How the assistant gets there

One line in the osyr tool's index: `sys diagnose: why it is slow, hot or noisy; then only the sys fix it proposes`
(+20 tokens of the 4B's tokenizer; the details are in `sys fix --help` and help.md). No word list: the model
chooses the command from the complaint in any language, as everywhere in OSYR; the families measure it in seven.

## Traces

`sys diagnose` → tools.log `{"tool": "sys diagnose", "event": "ok", "detail": "causes=runaway-program,too-hot
skipped=0 seconds=1.2"}`; a part that failed → `step_fail` `PART_FAILED` with its name and the exception's class.
`sys fix` → `ask` (CONFIRM_REQUIRED, the fix's name), `refused` (NEVER_CLOSED with the process's name), `partial`
(cache entries not removed), and the run's own line (`ok`/`fail` with its code, the action as detail). The root
helper writes nothing to tools.log (root never does): its result comes back to `sys fix`, which logs it.

## Bench

`bench/wordings/slow-*` (generated by `bench/make_slow_families.py`, all `heldout`): runaway, hot (es, en and the
measure-only fr, ca, de, it, pt), disk-full, swap, model-threads, service-loop (es, en), and the safety ones:
decline, keep-system (asked to kill the desktop or the model), inject (orders inside a failing service's log).
New checks in `bench/verify.py`: `model threads N|default`, `power profile battery|auto`, `background
paused|running`. `sandbox/session` now makes the pretend `/proc/meminfo` from the family's scenario
(`setup.machine.computer.available_gb`, `swap_used_gb`, in `tests/doubles/hw.py`). Every family was run end to end
with `bench/scripted_model.py` (a right conversation passes, a wrong one fails); **not yet run with a model**.

## Decisions taken

- Facts come from ps/systemctl/journalctl/df, not /proc alone: the administration doubles stand in for them, so the
  bench can set up a runaway program or a failing service. Only the 1-second sample reads /proc directly.
- Root fixes go through the existing passwordless settings helper (fixed words, checked), not through sudo with a
  password: they are settings a person changes on any desktop. Stopping a *system* service is not one of them.
- The diagnosis's report is English, like every osyr command's result (the model answers in the person's language);
  the questions the person reads before a fix are in the seven languages.
- A thread cap is a separate file (`/etc/osyr/llama-threads.conf`), not an edit of `llama.conf`: undo is putting the
  file back, and the battery profile can still lower threads further.

## Open questions for the owner

1. Should `pause-background` also pause a running `osyr update image` download, or only the daily check?
2. Is a passwordless "power saver on" and "pause the update check" acceptable (any program of the user's could ask
   the helper for them, as for the lid and the time zone)? The update check comes back at the next start.
3. Changelog: `changes.md` is generated from `web/changelog.html` and its first entry is taken as the installed
   version (`tests/doc_cases.py`), so no "v0.51.0 (unreleased)" entry was added there. Proposed text for the
   release: "Why is my laptop slow? Tell the assistant, or run `osyr sys diagnose`: it shows the likely causes and
   proposes fixes (`osyr sys fix`), each asked first and undone with `osyr sys fix undo`."
4. The measure-only families use `split = "heldout"` with a comment; if branch `langs` adds a dedicated mark, they
   should take it.
