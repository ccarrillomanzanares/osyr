---
id: osyr-cli
title: The osyr command and its JSON answers
short: The osyr command
summary: One command for the person and the assistant: how cli.py dispatches to each space, the result shape every command returns, help for the model, and the trace each run leaves.
order: 60
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/bin/osyr
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/result.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/__init__.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/yesno.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/procname.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/version.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/doc.py
  - board/osyr/rootfs-overlay/usr/bin/osyr-help
  - board/osyr/rootfs-overlay/usr/share/osyr/help.md
  - board/osyr/rootfs-overlay/usr/share/osyr/changes.md
  - scripts/changes-md.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/term.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/completion.py
  - board/osyr/rootfs-overlay/usr/share/osyr/osyr-completion.bash
  - scripts/gen-osyr-completion.py
commands: [version, doc]
commit: 842d583d
---

## Why this piece exists {#why}

OSYR is built for a small local model. A model of a few billion parameters is good at following a fixed recipe and
bad at reading the free-form output of Linux tools: `nmcli`, `iw`, `lsblk` and `systemctl` all print differently, and
a mistake in reading them is a wrong action. The project's answer (see [[start-here]]) is to adapt the system to the
model: give the whole system **one command, `osyr`**, whose answers always have the same shape.

The same command is used by the person in a terminal. So a person typing `osyr net status` and the assistant running
it get the same program, the same checks and, with `--json`, the same fields. This chapter explains how that command
is put together: how it finds the right code for a command, what every answer looks like, how help works for the
model, and the few small helpers every command shares. What each command does inside belongs to the chapter of its
area; the full list is in [[commands]].

## From the keyboard to a command {#dispatch}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr}} is eleven lines. It names the process `osyr`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/procname.py#own}}), puts `/usr/lib/osyr` on the import path and
calls `main()` from {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#main}}. Everything else is a Python
package, `osyr`, in `/usr/lib/osyr/osyr/` (the folder's `__init__.py` is a one-paragraph description of the
contract).

### Spaces and `register` {#register}

A **space** is the first word after `osyr`: `net`, `ui`, `files`, `update`... Each space is one module (or a small
package) and each module has a function `register(sub)`. It adds its own sub-parser to the main parser with
`sub.add_parser(name, help=...)`, adds its sub-commands and options, and attaches the function that runs each one
with `set_defaults(func=...)`. `ui` is a good example: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py#register}}
registers `brightness`, `keyboard`, `clock` and `screenshot` itself, and asks `idle`, `theme` and `display` to add
theirs ([[desktop]]). It also adds `ui restore`, a command of the person's alone: it is left out when the parser is built inside the chat (`PERSON_COMMANDS` in `ui.py`, or `OSYR_CHAT_SESSION`).

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#build_parser}} is the one place where the list of spaces
exists. It imports every module and calls its `register`, in one fixed list (nearly alphabetical); `people` ([[people-and-homes]]) is
loaded separately, and only when its file exists (an error inside it is not hidden). The parser is **argparse** from
Python's standard library, wrapped in a small class, `Parser`, whose `error()` raises `UsageError` instead of printing
and exiting. That is how the assistant's chat can ask "is this command valid?" without the parser writing to the
screen.

:::note
`--json` is accepted in any position (`osyr net status --json`). `main` takes it out of the argument list before
parsing, so no command has to declare it.
:::

### Running one command {#main}

`main(argv)` does this, in order:

1. Builds the parser and removes `--json`.
2. Checks whether the first word is a **Falken application** (`falken_app`): a word that is not one of osyr's own
   spaces but is the name of an installed application, as in `osyr notes list`. Those commands are not in the parser;
   each application declares its own, and `falkencli.run` handles them ([[falken-apps]]). A space of osyr's own always
   wins over an application with the same name.
3. Otherwise parses the arguments. A mistake becomes the result `USAGE` with the hint "Run: osyr --help".
4. Runs the command's function, `args.func(args)`, which returns a `Result` (below).
5. If anything raises, the answer is still a result, `INTERNAL_ERROR`, with the hint "A fault in OSYR itself, not
   something to try again" and the line that says how to report it. Ctrl+C ends with exit code 130. One kind of
   fault is not a fault of OSYR: an `OSError` about a file or folder with one of the error numbers in `FILE_ERRNOS`
   (read-only disk, no permission, full disk, no such folder...) becomes the result `FILE_ERROR`, with the place
   and the reason in plain words from `why_not` (`_WHY` in `result.py`), because it is the person's problem. A command
   that knows better has already answered in its own words (as `osyr passwords export` does with `CANNOT_WRITE`), so
   this is the net under it; the place is still traced as a crash, so that a command that should have caught it is found.
   Which `OSError` counts is decided by `persons_file_error` in `cli.py`: disk errors (`DISK_ERRNOS`: read-only, full, no permission, input/output) always do when they name a file,
   but "no such file" and the like only for a full path outside OSYR's own places (`SYSTEM_PLACES` and the person's `osyr` folders); an error from starting a program, or a missing
   file of OSYR itself, stays `INTERNAL_ERROR` ([[glossary#file-error]]).
   (New in v0.72.0.)
6. **Leaves a trace** (`trace.record`) of the command's words, its result code and how long it took. Never its
   arguments or its answer. Traces are what the problem report collects ([[diagnostics]]). Two exceptions record only
   failures: `clipboard record`, which runs at every copy, and a result marked `quiet` (since v0.73.0: an ok answer
   that did nothing, such as a timer's run of the reminders that had nothing to tell, `remind.py`).
7. Prints the result and exits with 0 (`ok`) or 1.

## The shape of every answer: Result {#result}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/result.py#Result}} is the only thing a command returns. Its fields:

| Field | Meaning |
| --- | --- |
| `ok` | true or false |
| `code` | a stable code in English, `OK` or an error such as `NET_NO_LINK`; this is what scripts and the model branch on |
| `data` | only what is needed, as a small dictionary |
| `hint` | the suggested next step, one line |
| `confirm` | a token, set when the command refuses to do something destructive until it is confirmed |
| `text` | the same answer for a person (not part of the JSON) |
| `say` | for an application's answer, one sentence to be spoken (only added to the JSON when set) |
| `quiet` | an ok answer that leaves no line in the trace (not part of the JSON) |
| `trace` | extra counts and fixed words for the trace line (never the content) |

`emit(as_json)` prints it. With `--json` the line is `{"ok", "code", "data", "hint", "confirm"}` (plus `say`). Without
it a person gets the `text`, or `ERROR <code>` when there is none, then the hint; a failure goes to standard error.
`fail(code, hint, data, text)` is the short way to build a failed result. `REPORT` is a shared sentence ("the user
types /report in the chat, or runs osyr-diag") that hints add after a fault, so the model knows it must not run the
diagnostic itself.

:::why
Two rules keep the model out of trouble. The **code** is stable and documented, so a recipe can say "if
`NET_NO_LINK`, do X" instead of parsing words. The **hint** puts the next step in the answer, so the model does not
have to remember it. A hint is also an instruction the model will follow, so hints are written with care.
:::

### Confirming something destructive {#confirm}

A command that deletes, replaces or sends something does not do it the first time. It returns `ok: false`, the code
`CONFIRM_REQUIRED` and a one-time token in `confirm`, with the question in the hint (for example in `files.py`,
`archive.py`, `box.py`, `ai.py`). The command runs only when called again with `--confirm <token>`. In the chat, the
chat adds `--confirm` itself after the person says yes; a command written by the model that already carries
`--confirm` or `--elevated` is refused with `USAGE` (in `osyr-chat`; see [[guards]]).

## Help for the model: help_for and validate {#help}

The assistant's fixed instructions name the commands but cannot hold every option of every command. So the chat asks
`cli.py` for help only when needed:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#validate}} says whether a command exists and parses, and
  returns the error otherwise. The chat calls it before asking the person to approve a command, so nobody is asked
  about a command that does not exist, and the model gets the error to correct itself. For a Falken application it
  accepts the command: the application checks its own arguments.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#help_request}} says whether the words are a request for
  help (`screen record --help`). It counts only when every word before `--help` is the name of a command: in
  `box run du -h x` the `-h` belongs to `du`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#help_for}} writes that help: a usage line, the
  sub-commands and the options, each with the parser's help text, cut at 1,500 characters. It hides what the model
  must not see: options whose name matches `HIDDEN_OPTION` (`password`, `key`, `secret`, `token`, `insecure`, `yes`,
  `confirm`, `elevated`) and the steps that the system runs by itself (a help text starting with `(at boot)`,
  `(emergency` or `(desktop start)`, or suppressed). The maintainer's own command (`release`, in `cli.py`'s `UNLISTED`) is in no
  usage line, list of choices or help, for anyone: only typing it reaches it. Shell completion still offers it.

The chat uses these three in `osyr-chat` (the `osyr_cli` calls, see [[assistant]]); the tool's name in the trace is
built by `command_words`, which keeps only names of sub-commands, never an argument.

## Help for people and for the model: help.md {#doc}

One file holds the user documentation, {{file:board/osyr/rootfs-overlay/usr/share/osyr/help.md}}. It is Markdown: each
`##` section is a topic. Three programs read it:

- {{file:board/osyr/rootfs-overlay/usr/bin/osyr-help}} (Super+F1 in [[glossary#sway|sway]]) shows it in a terminal, in colour, through
  `less`; with `--plain` it prints it plain.
- The website's help page is made from it by `scripts/render-web.py`.
- `osyr doc` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/doc.py}}) searches it, for the assistant and the
  person.

`osyr doc` with no words lists the topics. With words, `doc` scores each section (`score`): words that are in the
title count three times, words in the body once, and a hidden line `<!-- search: ... -->` at the end of a section
adds more words (other ways to say it, in Spanish and other languages) that are never shown; the whole question found as a phrase in
those words adds two more. It returns the best two sections,
cut to `MAX_CHARS` = 3000 characters in all. When nothing matches, the code is `DOC_NOT_FOUND` and the hint says to
say so and not to invent steps.

### Versions: `osyr doc changes` and `osyr version` {#version}

`osyr doc changes [vX.Y.Z]` reads {{file:board/osyr/rootfs-overlay/usr/share/osyr/changes.md}}: one `##` section per
version. The file is a plain-text copy of the website's changelog, written by {{file:scripts/changes-md.py}}, which
keeps the newest `KEEP` = 6 versions (`tests/doc_cases.py` fails while the two differ). The first section is the
version of the **code** installed, because the file arrives with a code update.

`osyr version` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/version.py}}) prints the version, the commit and
date of the build, the system slot (A or B, [[boot-and-slots]]), the commit of the last code update and the AI model.
The version it shows is `newest()` from `changes.md`, falling back to the image's `build-info`. `osyr version --sync`
(hidden from help) is run as root at every boot by `osyr-version-sync.service`: it writes that version into
`/etc/osyr/build-info` and `/etc/os-release`, so the two stay right after a code update or a rollback
([[updates]]).

## Small helpers every command shares {#helpers}

| File | What it gives |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/yesno.py}} | `yes()`, `no()` and `always()`: a typed answer to a question in the seven languages (`y`, `sí`, `oui`, `ja`, `sì`, `sim`...). An empty answer is the question's default. Written after "oui" and "ja" were taken as a no. `typed()` asks a command's question in place of `input()`: only keys pressed after the question count, and a pasted text waits for Enter. When keys keep coming, the answer is `stuck` (empty, or "n" where the default is yes) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/term.py#read_password}} | reads a password showing one `*` per character; Backspace and Ctrl+U work. What was typed or pasted before the prompt is dropped, and keys that do not stop are waited out (v0.76.0), so one paste cannot answer a password and its repeat |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/procname.py#own}} | gives the process its own name in `ps`, `pgrep` and `top`, so that `pkill python3` never ends the assistant or OSYR's services |

`procname.own` writes the kernel's short name (`/proc/self/comm`, 15 bytes) and then the command line in the process's
own memory (`/proc/self/mem`), without any extra package. If it cannot, it leaves the name as it was: it can never
stop a program from starting.

## Tab completion {#completion}

In a terminal, Tab completes `osyr` commands. The words come from the command's own parser:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/completion.py}} walks `build_parser()` and gives, for every level,
its sub-commands and options, and file names only where an argument takes a file (by its name: `file`, `path`,
`folder`...). Options that carry a secret or skip a question, and the steps run at boot, are left out, as in the
assistant's help (`cli.HIDDEN_OPTION`). The words are **static**: nothing is read from the vault, the files or the
system when Tab is pressed, so it is instant and cannot give a secret away.

{{file:scripts/gen-osyr-completion.py}} writes the result as a self-contained bash script,
{{file:board/osyr/rootfs-overlay/usr/share/osyr/osyr-completion.bash}} (the image has bash's built-in completion but not
the bash-completion package), and `--check` fails when the shipped file is not what the parser gives now. The person's
`.bashrc` sources it ([[install-and-first-start]]). `tests/completion_cases.py` runs real completions in bash.

## What this does and does not give {#limits}

- The contract is the same for all commands, but each command fills `data` as it needs; the guide's [[commands]]
  page lists the commands, not the fields.
- Help for the model (`help_for`) is a convenience, not a security measure: what the model may run is decided by the
  guards ([[guards]]).
- `osyr doc` finds sections by shared words, not by meaning, so a topic needs the words people use (that is what the
  hidden `search:` lines are for).
