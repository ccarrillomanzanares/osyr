---
id: commands
title: Every osyr command
summary: The full list of osyr commands, read from the command line's own parser when this guide was built, with the file that implements each one and the chapter that explains it.
order: 900
kind: reference
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py
commit: acf38471
---

This list is not written by hand: the guide's builder asks the parser of the `osyr` command for every command and
subcommand ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#build_parser}}), so it is always complete for
the code it was built from. Each space registers itself from its own module (a function `register`); the "Code"
column is the module whose function runs the command. The help texts are the parser's own, in English.

Steps marked as internal are run by the system itself (at boot, by the desktop) and are hidden from the assistant's
help; `ui restore` is yours alone, and the assistant does not have it. How the command line works is explained in [[osyr-cli]].

## How to read the list {#read}

Each space (the first word after `osyr`) has its own table. Sub-commands are indented under their parent. The columns:

- **Command**: what you type after `osyr`. Every command also accepts `--json`, in any position, and answers with the
  same five fields ([[osyr-cli#result]]).
- **What it does**: the help text of the parser, in English whatever the page's language.
- **Code**: the file whose function runs the command (for a space with many parts, the module most of them come
  from).
- **Chapter**: the chapter of this guide that explains it. Where it is empty, no chapter claims that command yet.

## What is not in the list {#not}

- **Falken applications.** Commands such as `osyr notes ...` are declared by each application, not by the parser, so
  the builder lists them apart, after the spaces, with each application's description ([[falken-apps]]).
- **Hidden options.** Options that carry a secret or skip a question (`--confirm`, `--yes`, `--password`...) are
  left out of the assistant's help on purpose ([[osyr-cli#help]]).
- **Other programs.** Many programs are called `osyr-something` (`osyr-chat`, `osyr-diag`, `osyr-install`). They are
  programs of their own, not parts of the `osyr` command, and are explained in the chapters of their areas.

:::commands
:::
