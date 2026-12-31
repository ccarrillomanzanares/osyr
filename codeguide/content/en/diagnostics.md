---
id: diagnostics
title: Diagnostics: traces, self-tests and problem reports
short: Diagnostics
summary: How OSYR helps when something is wrong: the trace every tool leaves, osyr sys and its hardware test, the slow-computer diagnosis, osyr-hwtest, and the problem report and its receiver.
order: 190
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/trace.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-trace
  - board/osyr/rootfs-overlay/usr/bin/osyr-diag
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagdesks.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagmem.py
  - board/osyr/rootfs-overlay/usr/bin/osyr-hwtest
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sys.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slow.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/thermal.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/power.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/powerlimit.py
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-power-limit.service
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-power-limit-event
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/keyswap.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clock.py
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-power.service
  - board/osyr/rootfs-overlay/etc/osyr/power.conf
  - board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-power.rules
  - board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/
  - board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-resumed
  - board/osyr/rootfs-overlay/etc/osyr/diag.conf
  - scripts/diag-server.py
  - scripts/osyr-diag-receiver.service
  - board/osyr/rootfs-overlay/etc/modprobe.d/rtl8723be.conf
commands: [sys]
commit: 981e7eb9
---

## Why this piece exists {#why}

OSYR runs on ordinary computers that nobody tested before: a wifi chip with a bad driver, a fan that is clogged, a
battery that is worn out. When something goes wrong the owner cannot always say what, and the person who fixes it
cannot see the machine. So OSYR has four helpers, from the smallest to the largest:

1. **A trace.** Every tool writes one line about every run, so a later report can say what failed and when.
2. **Self-tests.** `osyr sys selftest` and `osyr-hwtest` check the hardware and say what works.
3. **A diagnosis.** `osyr sys diagnose` answers "why is my computer slow?" and proposes fixes.
4. **A problem report.** `osyr-diag` packs the logs and the test results and, if the person agrees, sends them to a
   receiver that the project runs.

One rule runs through all four: what leaves the computer is **chosen by name and checked**, and it never holds what
the person wrote, said or stored. Each section below says what that means for its part.

## The trace: one line per run {#trace}

The file {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/trace.py}} writes `~/.local/state/osyr/tools.log`, one JSON line per run of a
tool. A line has the time, the `tool` (the command's own words, such as `box install`; never what follows them), an
`event` (`ok`, `fail`, `crash`, `interrupted`...), a result `code` (such as `NET_NO_LINK`), the `seconds` it took and
a short `detail`.

Who writes it: `main()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py}} records every `osyr` command after it ends
([[osyr-cli]]), with the failure's frames when it crashed. A Python tool can wrap its work in the class
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/trace.py#timed}}. A shell script calls the small program
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-trace}} (`osyr-trace TOOL EVENT [CODE] [SECONDS] [DETAIL]`, which always exits 0).

Three rules keep the log harmless:

- **The log checks what it is given**, whoever calls. A tool name that is not plain lowercase words, an event or a
  code in a wrong shape: all become `?` (`record`, with the patterns `TOOL`, `EVENT`, `CODE`).
- **The detail is scrubbed** by `scrub`: web addresses, mail addresses and folders are replaced (a path keeps only
  its file name), it becomes one line and is cut to `DETAIL_MAX` (200) characters. `clean_fields` does the same for
  the free-text fields of the chat's own log.
- **A crash names places, not messages.** `crash` writes `cli.py:71 main > box.py:412 make ; OSError`: file names,
  line numbers, function names and the error's class, never the error's text (it could hold a title or a name). A file error that `cli.py` turns into the result `FILE_ERROR` ([[osyr-cli]]) is still traced as a crash, so that a command that should have handled it is found (v0.72.0). Only an error about the person's own file counts as `FILE_ERROR` (`persons_file_error` in `cli.py`): a missing program, a missing file of OSYR's own (under `/usr`, `/etc`, `/run` or `~/.config/osyr`) or an error with no file named stays `INTERNAL_ERROR`, a fault of OSYR itself.

Nothing here may cost a tool its work: a log that cannot be written is skipped (`record` catches everything). The
log is moved to `tools.log.old` past `LOG_MAX` (256 KiB). When root runs a command (the update from the chat, a
timer) nothing is written: root's home is not the person's, and root must not write in a folder the person owns.

:::why
The owner's rule is that every tool leaves a trace, and that errors are shown and never swallowed. Without the
trace a report would say "it did not work" and nothing else. With it the person who reads the report sees which
command failed, with which code, after how many seconds, and in which function if it crashed, and can still not see
a single thing the person typed.
:::

## The system commands: `osyr sys` {#sys}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sys.py}} owns the `osyr sys` command and builds its sub-commands in `register`; the
heavier ones live in the files below it. (One more sub-command, `sys sudo`, belongs to [[guards]].)

| Command | File | What it does |
| --- | --- | --- |
| `osyr sys status` | `sys.py` | what needs the person's attention: the factory password, and the browser when it is old or not safe |
| `osyr sys selftest` | `sys.py` | tests the hardware, one line each |
| `osyr sys thermal` | `thermal.py` | CPU temperature, speed and throttling |
| `osyr sys power` | `power.py` | the automatic battery / plugged-in profile |
| `osyr sys power limit` | `powerlimit.py` | the processor's sustained power limit while plugged in |
| `osyr sys diagnose`, `osyr sys fix` | `slow.py` | why it is slow, and the fixes |
| `osyr sys time` | `clock.py` | date, time zone and clock sync |
| `osyr sys keyboard` | `keyswap.py` | the keyboards; swaps the Alt and Windows keys of one |

### The self-test {#selftest}

`selftest` in `sys.py` runs the list `TESTS`: `cpu`, `gpu`, `displays`, `backlight`, `battery`, `thermal`, `wifi`,
`bluetooth`, `sound`, `model` and `voice`. Each test is a small function that returns a state (`ok`, `warn` or
`fail`) and one line of detail. A test that raises an error becomes a `fail` with the error's class and message, so one broken
test never stops the others. The command succeeds when no test failed; with failures it answers
`SELFTEST_FAILED` and its hint tells the reader to send a report (`REPORT`).

The `model` test (`t_model`) asks the local model for its health, which loads the model if it is idle. When an outside
AI provider is chosen it does not: the local model is not needed then, so the test only looks (`local_up` in `ai.py`)
and answers `warn` with "not checked", whether the model happens to be loaded or not. A report's self-test once
started the 5 GB model on a computer that used a remote provider.

The sound test, `t_sound`, is the most interesting. It plays a 1000 Hz tone through the speaker while it records
with the microphone, then looks for that tone in the recording with the Goertzel method (`goertzel`: the share of
the signal's energy at one frequency). If the share is above 0.05, both speaker and microphone work. If the
microphone recorded only silence it says so, and names the likely causes. The volume is raised only during the test
and put back as it was. A short beep is heard on purpose. It records from the default input on purpose: it checks that the default output reaches the default input, so unlike OSYR's listening it does not go through the one microphone rule in `micpick.py` ([[voice#micpick]]).

### Temperature and throttling {#thermal}

The local model keeps the processor busy for minutes, and a thin computer then heats up and lowers its own speed
(*throttling*), so answers get slow for no visible reason. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/thermal.py}} reads the
numbers from `/sys`: the temperature (`cpu_temp`, from the CPU's own sensor, else the package zone, else the hottest
zone), how many times Intel's counters say the CPU was throttled since boot (`throttle_count`), and the average
speed as a share of the maximum (`freq_percent`). From `HOT = 90` degrees it warns. `osyr sys thermal`, the bar, the
self-test (`selftest_check`) and the slow-computer diagnosis all read these same functions.

### The power profile {#power}

On battery a laptop should save power; plugged in it should run at full speed. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/power.py}}
does this by itself: `apply` picks the profile (`on_ac`) and then changes three things, only if the profile
really changed:

- the CPU's energy preference (`set_epp`: `balance_power` on battery, `balance_performance` plugged in), when the
  driver has one;
- the screen brightness (`set_brightness`): lowered to `BATTERY_BRIGHTNESS` if it was higher, and restored when the
  charger returns, unless the person changed it meanwhile;
- the model's threads (`set_llama`): fewer on battery. The model server cannot change threads while it runs, so
  `restart_llama_when_idle` restarts it only when it is not answering, and otherwise tries again a minute later.

Two things start it: {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-power.service}} at boot, before the model, and a udev rule,
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-power.rules}}, every time the power source changes. The settings are in
{{file:board/osyr/rootfs-overlay/etc/osyr/power.conf}} (`ENABLED`, `BATTERY_BRIGHTNESS`, `BATTERY_LLAMA_THREADS`). The unit is
confined: it may write only `/run` and sysfs, and may talk only to this machine. See [[model-server]] for the model.

**Plugged in or not.** `on_ac` first leaves out the supplies of scope `Device` (the battery of a mouse or a keyboard
is not the computer's). With no battery left it answers "plugged in" (a desktop or a virtual machine). A battery whose
status is `Discharging` means "on battery", whatever else is online. Otherwise a supply of type `Mains` that is online
counts, and a `USB` one counts only when it says it negotiates power (`[PD` in its `usb_type`) or the battery is being
charged (`_charger_is_real`): a phone or a hub on a plain USB port shows as online too, and is not a charger.

`osyr sys power` with no words is `show`: it tells whether the computer is plugged in, the battery level, and,
for a machine without a battery, says so plainly and gives the model a hint, because a small model once answered
"the level is not shown" for a laptop whose battery was out.

### The processor's power limit {#power-limit}

Many laptops are sold with a lower *sustained* power limit (Intel calls it PL1: how many watts the processor may draw
for a long time) than the processor itself allows, so a long answer of the local model runs slower than it could. The
firmware sets that limit again at every start, so a value changed by hand is lost. `osyr sys power limit`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/powerlimit.py}}) keeps the administrator's choice and applies it
again by itself.

- **What is written.** Only the long-term constraint (`constraint_0`, named `long_term`) of the processor's package
  domains in `/sys/class/powercap` (`domains`), in both of Intel's interfaces when present (`intel-rapl:N`, the msr
  one, and `intel-rapl-mmio:N`). The short-term limit is never touched, nor anything else. A computer without
  powercap (a virtual machine, an AMD processor) answers `POWER_LIMIT_UNSUPPORTED` and nothing changes.
- **The bounds** (`bounds`). The floor is `FLOOR_W` (5 W; less is taken as a typing mistake). The ceiling is twice the
  highest of the firmware's own value and the maximum the processor reports, capped at `HARD_MAX_W` (65 W). Twice,
  because the reported maximum is often only the nominal power, below what the processor may sustain; but a typing
  mistake like 250 must not get through. A value outside answers `POWER_LIMIT_OUT_OF_RANGE`.
- **Only plugged in.** With a limit chosen and the charger in (`on_ac`), the chosen watts are written. On battery, or
  after `osyr sys power limit default`, the values that were there just before OSYR's raise are written back. With no
  limit chosen, or when OSYR raised nothing during this start, nothing is written at all: a firmware that lowers the
  limit on battery by itself is left alone.
- **The mark** is `/run/osyr/power-limit-state.json`: per domain, the value read before the first raise of this start
  (`before`) and the value OSYR wrote (`wrote`). A value is written back only where the domain still holds exactly
  what OSYR wrote; if the firmware changed it since, OSYR writes nothing there and drops the mark. A problem (a
  register the kernel refuses, a hand-edited value outside the bounds) is said once per start; its repeats end
  quietly with success.

**Who changes it.** Anyone may look: `osyr sys power limit` with no words (`show`) gives the limit now and the
firmware's, the chosen one, plugged in or not, the allowed range, the package temperature and the throttle count from
`thermal.py`. Changing it (`limit`, with whole watts such as `25` or `25W`, or `default`) is for an administrator: the
command calls `osyr-settings-root power-limit` through `sudo` (the rule allows it to the group `wheel` only;
[[security-hardening#settings-root]]), and that helper, as root, runs `osyr sys power limit-apply --set`, which checks
the bounds, writes `/etc/osyr/power-limit.conf` (one line, `LIMIT_WATTS=`; `write_conf`) and applies it (`apply`).
Another person gets `ADMIN_ONLY`. The answer's hint tells the assistant to ask the person first, as for any change.

**When it is applied.** {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-power-limit.service}} runs
`osyr sys power limit-apply` with no value, as root: at boot (it is enabled in the preset and also wanted by
`osyr-power.service`, for a system updated by code only), and after a resume from sleep, since the firmware may set its
own limit again then. It may write only `/run` and sysfs, and has no network. The udev rule
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-power.rules}} starts it in two more cases: when a powercap
domain appears (its kernel modules sometimes load after boot), and when the power source changes. For the second, the
small script {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-power-limit-event}} compares the supply's type, online
state and status with the last ones it saw (kept in `/run/osyr/power-limit-seen/`), and starts the unit only when one
changed, so the battery's periodic events start nothing.

:::why
The processor's own heat protection stays in charge: it still slows down when it is too hot, whatever the limit
says. OSYR writes no processor register directly and changes no voltage; it writes one value through the
kernel's powercap files, only plugged in, and puts back exactly what it found.
:::

### The keyboard: Alt and Windows keys {#keyboard}

Some keyboards send the Alt and Windows (Super) keys the other way round, and OSYR's shortcuts use Super.
`osyr sys keyboard` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/keyswap.py}}) lists the keyboards sway sees
(`sway_inputs`; a virtual keyboard is left out) by a short name with serial-like words removed (`short_name`), and
says for each whether the keys are swapped. `osyr sys keyboard swap-alt-win on|off [keyboard]` changes one; the name
may be left out when only one keyboard is connected.

The setting is per keyboard and per person: one line `input "<identifier>" xkb_options altwin:swap_alt_win` in the
person's own `~/.config/sway/config.d/11-osyr-keyboard-swap.conf`. sway reads that folder at login and applies the
line again whenever that keyboard is plugged in, so nothing else has to run; the command also sends the same line to
sway at once (`swaymsg`). The keyboard keeps its layout and repeat rate. No root is needed: the file is the person's.
The only text that goes into the file is the identifier sway reported, and only if it matches `ID_OK` (letters,
digits and a few signs): a device's name is chosen by whoever made the device, and a quote or a `;` in it would
otherwise write a sway command (`KEYBOARD_ID_REFUSED`).

### Time and time zone {#clock}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clock.py}} shows the date, the zone and whether the clock is set from the Internet
(`show`), lists zones by country or city (`list_zones`) and sets a zone (`set_zone`). Setting needs root, so it
goes through the helper `osyr-settings-root` with a rule that allows only that form without a password. The zone's
truth is the `/etc/localtime` link (`link_zone`). After a change it sets the reminders' timer again (`arm` in
`remind.py`, [[everyday-tools#timed]]), because that timer was set from the old zone's clock.

### Laptop-specific settings {#hardware-files}

A few small files in the image exist because of real laptops:

- {{file:board/osyr/rootfs-overlay/etc/modprobe.d/rtl8723be.conf}} turns off power saving of the Realtek RTL8723BE wifi chip (common in
  HP laptops of 2014-2017): waking its radio locked a CPU for minutes and froze the machine, and the link's own
  power saving made it drop the access point. Its comment says where this was measured.
- {{file:board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-resumed}} runs after every resume and writes the uptime into
  `/run/osyr/resumed`. The assistant reads it (`since_resume` in `warmup.py`): right after waking it waits a while for
  a remote model the network cannot reach yet, instead of falling back at once, and it does not believe a speed
  measured right after waking.
- {{dir:board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/}} holds a drop-in that makes `sleep.target` pull in the unit that
  locks the screen before sleep. The lock itself is explained in [[login-and-session]].

## "Why is my computer slow?" {#slow}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slow.py}} is the longest file of this piece, and it exists because the commonest
complaint on an old computer is "it is slow". `osyr sys diagnose` looks, in a few seconds and without changing
anything, at what usually causes it, and ranks the causes.

**Looking.** `gather` collects the facts, each part on its own, so one that fails is noted (a `step_fail` line in
the trace, and a list `skipped` in the answer) and the rest goes on: the processes and the CPU load (`processes`,
`sample`), memory and swap (`memory`), free disk space and waits (`disks`), temperature and fans (`thermal`, `fans`),
the power profile, failed or restarting services (`services`), errors of the last hour in the journal (`journal`),
the model's own threads and memory (`model`), and background jobs (`background`). The standard tools (`ps`,
`systemctl`, `journalctl`, `df`) and `/proc` and `/sys` are the sources, so the tests can replace a whole computer
with a fake one.

**Judging.** `analyse` turns the facts into **causes**, each with a score, evidence in plain words, and proposed
fixes. Examples of cause ids: `runaway-program`, `memory-full`, `disk-full`, `too-hot`, `model-threads`,
`power-saver-on`, `on-battery`, `service-loop`, `browser-tabs`, `background-jobs`, `log-errors`. The best five come
out most likely first. What only a person can do (clean the vents, add memory, change a battery) is **advice**, never
an action.

**Fixing.** `osyr sys fix` does one fix at a time:

| `osyr sys fix ...` | What it does |
| --- | --- |
| `close PID [--force]` | closes a program of the person's (`f_close`) |
| `stop-service NAME --user` | stops a service of the person's own |
| `clear-cache` | empties the person's cache folder |
| `power-saver on\|off` | the power-saving profile |
| `model-threads N\|default` | fewer threads for the local model |
| `pause-background` | pauses the daily update check (up to 24 hours) and syncing |
| `undo` | takes back the last fix that can be taken back |

Every fix first asks the person: it answers `CONFIRM_REQUIRED` with the question in the person's language (`ask`),
and the chat shows it. The token that confirms it is made by `token` and is passed with `--confirm`, a flag hidden from
the help that, as its comment says, carries the chat's yes, never the model's. What was done is saved in `~/.local/state/osyr/fixes.json` so `undo`
can reverse it (`save_fix`, `f_undo`).

:::why
The assistant must not be able to hurt the computer while it tries to help. So some things are **never** closed or
stopped, whatever is asked: the kernel's threads, the system's and other people's processes, the desktop, the
terminal, the shells, sound, the network, the chat and every OSYR program (OSYR Browser is not one of these: the
person may close it like any browser), and the model server (its threads are
lowered instead). The lists are `NEVER_CLOSE`, `NEVER_CLOSE_PREFIX` and `NEVER_STOP` in `slow.py`. Text read from
logs and from the process list is marked as data, not instructions (`NOTE`), because a hostile program could name
itself with a sentence aimed at the model.
:::

## The hardware test: `osyr-hwtest` {#hwtest}

The self-test cannot check everything: whether a beep was heard, whether a USB stick mounts, whether the lock
screen works. {{file:board/osyr/rootfs-overlay/usr/bin/osyr-hwtest}} is a guided test for a real machine. It does by itself all it can and
asks the person only what needs eyes or ears. The list is `TESTS`: `boot`, `boot-time`, `services`, `storage`,
`memory`, `selftest` (it runs the tests of `sys.py`), `model`, `vision`, `clipboard`, `bluetooth`, `network`, `web`,
`battery`, `usb`, `lock` and `dictation`; a reminder is checked too.

The `web` test uses OSYR Browser as the person does, through `osyr browser open`, `read` and `tabs` from their own
terminal, which needs no yes from the chat. The browser gives its pages only to a person at a terminal, so run from the
chat or a scheduled task the test fails and says so (`NEEDS_GRANT`). It opens and reads the OSYR web page (or
`OSYR_HWTEST_URL`), checks that the browser's window is one, on workspace 2 (`web-window`), and then, with small pages
served from the computer itself, that cookies survive closing the browser (`web-cookie`), that a page which goes to
another site, back and there again still shows each page (`web-cross-site`), and video and sound. It closes only the
tabs it opened, known by their addresses, and leaves the person's. A browser that was already open is closed (for the
cookie check) only after asking, and is opened again; without that yes the check is skipped. A browser the test started
is closed in order at the end.

Each test calls `record` with `ok`, `warn`, `fail` or `skip`. A question is asked by `ask`, which returns "nobody
there" under `--auto` or when there is no terminal, and then the test is skipped, never failed. Since v0.76.0 only keys pressed after a question answer it, and where
Enter would mean yes, keys that do not stop count as no. At the end the
result goes to `~/.local/state/osyr/hwtest/` as `last.json`, `last.txt` and a dated copy, and the program offers to
send it through `osyr-diag --no-screenshots --quick`.

| Option | Meaning |
| --- | --- |
| `--auto` | no questions: tests that need a person are skipped |
| `--no-send` | do not offer to send the result |
| `--only a,b` | only these tests (`--list` shows them) |

One test shows how it deals with slow machines. The browser test opens each page through `open_page`. The person's
open only hands the address to the browser, so `read_until` reads the page until it has come, for up to `READY_WAIT`
(150 seconds; the browser's first start after boot can be slow). Only the answers of a page still on its way (`COMING`,
such as `PAGE_NOT_READY` or `BROWSER_NOT_OPEN`) are waited through; any other refusal is final, and so is an address the
running browser could not be given (`ADDRESS_NOT_DELIVERED`). A page counts only when its words are there and its address is the one opened (`there`: the same host and a path that starts the same), so the page shown before cannot pass for it. A `web-open` failure also records the answer's hint, the only place where some errors give their reason.

The browser's media checks (`web-video`, `web-audio`) do not wait a fixed time: the video check reads the test page every 2 seconds until the video is 1 second in (at most `MEDIA_WAIT` = 30 seconds), and the sound check asks the person to click "Play sound" on the page (the browser starts sound only after a real click), waits at most `CLICK_WAIT` = 90 seconds for it and then at most `SOUND_WAIT` = 20 seconds for the sound ("AUDIO blocked" fails at once; no click, or `--auto`, is `skip`), because a slow machine starts the browser's media playback in seconds, not at once. Each detail of the report is kept on one line.

## The problem report: `osyr-diag` {#diag}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-diag}} is a shell script, on purpose: it must work from the text console even if the
desktop did not start. It collects into a private temporary folder (`umask 077`) and packs a `.tar.gz`.

**What it collects.** System and image data (`system.txt`, `build-info.txt`, the update log), hardware (`cpu.txt`,
`memory.txt`, `pci.txt`, `usb.txt`, `dmi.txt`), who holds the memory (`memory-by-program.txt`, from
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagmem.py}}: program names only, never a command line, with count, RAM and swap), power and temperature, graphics, sound (including the codec and
echo-cancel tests), voice files and sizes, the systemd journal and failed units, `oom.txt` (the programs ended
because memory ran out, this start and the one before, by name and size, and the place of the session's programs
now: [[login-and-session#memory]]), the model server's state and one
short speed measurement, the network, the browser's version, whether it is old and what the image records of its build
(`other-browser.txt`, and the launcher's own log of codes, [[the-box#other-browser]]), the result of `osyr sys selftest` and the last `osyr-hwtest`. Each command runs
through `run`, which limits it to `RUN_TIMEOUT` seconds (20 by default) so nothing can hang the collection.

**What it never collects.** It does not take AI provider keys, wifi passwords (`/var/lib/iwd` is left alone), the text
of reminders (only how many there are), or `shell.log` (every command the assistant ran). The logs from the person's
state folder are sent **by name**: the list `SENT_LOGS` (it includes `sway.log` and, since v0.73.0, `sway.log.tail`,
the last lines of a long session that `osyr-logcap` keeps when `sway.log` is full; [[login-and-session#logcap]]), and a second list, `NEVER_SENT_LOGS`, of logs that stay. Among them are `browser-host.log` (the browser's messaging host) and `camera.log` (each use of the box's camera, with the person's program names; in v0.72.0, also `microphone.log`, the same for the microphone), and their `.old`. A
new log is not sent until someone decides it should be; the test `tests/diag_cases.py` fails if the tree can
write a log that is in neither list. The Falken applications ([[falken-apps]]) are described only by how they work:
`osyr-diag-apps` starts each one apart and reports counts and yes/no answers, never a note, a mail or a title. The browser's
link and downloads logs are not copied either: the report gets how often each link event and reason happened in 14 days
(`apps/browser-link.txt`) and, for downloads, lines rebuilt from checked fields only, never an address or a file's name
(`apps/browser-downloads.txt`).

**What it asks.** With a terminal it first asks what happened; the text goes into `description.txt`, the first thing
a reader sees. Then, each one optional and off by default: pictures of the desktops, which of the
last three screenshots to include (maximum 4 MB each and 12 MB together), and the last five conversations of the
last seven days (`SEND_CHATS`, up to 2 MB).

**The desktops, one by one.** The fault is often on another desktop than the one in view. When the terminal is a sway
window, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagdesks.py}} moves to each workspace that has windows, so the person
sees what would be captured, asks yes or no for that one (also with `--shot-now`), takes the picture only on yes, and at
the end returns to the workspace and the window the person had; the report's own terminal steps aside to the scratchpad
while a picture is taken. A desktop with a vault or secret window (its key prompt too), a call's video, or a locked screen is not even shown; a password filled into a page does not refuse (that rule is only for the assistant's own picture): the person sees the desktop, is reminded to check it when a fill happened, and decides. Without sway, without a terminal, or when the terminal is not a sway window, it asks once about the screen in
view, as before. Finally it **lists every file with its size and asks "Send this
report?"**. Each of these questions is answered only by what is typed after it: what was typed or pasted before is dropped. Without a terminal it does not upload at all, unless `--yes` was given by a program the person started
knowing it sends a report.

| Option | Meaning |
| --- | --- |
| `--local` | collect only; the file stays in `/tmp` |
| `--yes` | upload without asking |
| `--quick` | no self-test and no model speed test (`osyr-hwtest` already did them) |
| `--message TEXT` | the description, without asking |
| `--chats` / `--no-chats` | include or not the conversations |
| `--screenshots` / `--no-screenshots` / `--shot-now` | screenshots without asking |

**Where it goes.** {{file:board/osyr/rootfs-overlay/etc/osyr/diag.conf}} gives the address (`URL`) and the default for conversations
(`SEND_CHATS=ask`); each person can override the second in `~/.config/osyr/diag.conf`. The upload token is a separate
file, `/etc/osyr/diag.token`, readable by root and the group `osyr-people` only, so any person may send a report but
other programs may not. The token goes to `curl` in a header file, never on the command line, where `ps` would show
it. After the upload the outcome is written to the trace (`report ok` or `report fail CURL_n`), and the bundle is
deleted; it stays in `/tmp` only with `--local`, with no upload configured, or after a failed upload, so the person
can copy it by hand.

## The receiver {#receiver}

The other end is {{file:scripts/diag-server.py}}, a small Python server (standard library only) that runs on the
project's own server behind Apache, at `https://ccmai.org/osyr-diag/upload`. It is not part of the image. Its rules,
from the code:

- the `Authorization: Bearer` token must match (`hmac.compare_digest`), else `403`;
- one upload is at most `MAX_UPLOAD` (64 MB); all reports together at most `MAX_TOTAL` (2 GB), else `507`;
- one visitor may upload once per `MIN_INTERVAL` (10 s) and 24 times a day (`limited`; an IPv6 visitor counts as
  its whole /64, `bucket`);
- the file is written as `.part` and renamed only when complete (`save_upload`), and named from the date, the host
  name (cleaned) and a random suffix;
- reports older than `KEEP_DAYS` (30) are deleted every hour (`expire_reports`).

The same server also does the pairing of AI providers (`osyr ai pair`); that is not diagnostics and is not explained
here, except that its small JSON requests (`read_json`) must be strict UTF-8 and nest no deeper than Python can
parse, else they are a bad request. The service unit {{file:scripts/osyr-diag-receiver.service}} runs it as its own account, `osyr-diag`, with no
view of `/home`, only the loopback network, no capabilities, and a 256 MB memory limit; its header lists the install
steps.

## What is and is not protected {#limits}

- The **report is the person's decision**: nothing is sent without the "Send this report?" answer or `--yes`.
- The trace and the chosen logs are scrubbed, but the scrubbing is pattern-based; free text a person typed into a
  command's own words would not be in the trace, since only the command's words are kept, not its arguments.
- Conversations and screenshots may show private things; they are optional, off by default, and the question says so.
- The receiver keeps reports for 30 days and anyone with the token can send one: it is a support channel, not a
  secure archive.

## Where to look next

- How every command is built and answers: [[osyr-cli]].
- The checks of the system's own hardening, `osyr security status`: [[security-hardening]].
- The tests of this piece (`tests/diag_cases.py`, `tests/trace_cases.py`, and the cases of `slow`, `power`,
  `thermal`): [[tests-and-bench]].
