---
id: commands
title: Every osyr command
summary: The full list of osyr commands, read from the command line's own parser when this guide was built, with the file that implements each one and the chapter that explains it.
order: 900
kind: reference
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py
commit: 1bdfbf54
---

This list is not written by hand: the guide's builder asks the parser of the `osyr` command for every command and
subcommand ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#build_parser}}), so it is always complete for
the code it was built from. Each space registers itself from its own module (a function `register`); the "Code"
column is the module whose function runs the command. The help texts are the parser's own, in English.

Steps marked as internal are run by the system itself (at boot, by the desktop) and are hidden from the assistant's
help. How the command line works is explained in [[osyr-cli]].

:::commands
:::
