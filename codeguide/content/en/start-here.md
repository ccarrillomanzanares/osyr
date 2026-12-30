---
id: start-here
title: Start here: OSYR in one page
summary: What OSYR is made of, how the pieces sit on top of each other, where each one lives in the repository, and how to read the rest of this guide.
order: 1
kind: overview
files:
  - README.md
  - docs/ARCHITECTURE.md
  - board/osyr/rootfs-overlay/
  - configs/osyr_x86_64_defconfig
commit: 981e7eb9
---

## What OSYR is {#what}

OSYR is an operating system for ordinary computers with an AI assistant that runs **on the computer itself**, on its
processor, even without Internet. You talk or write to the assistant, and it does things on the computer for you:
connect to wifi, write a note, find a document, make a call, update the system.

It is not a program installed on top of another system. The whole system is built from source with **Buildroot**, a
tool that compiles a Linux kernel and a chosen set of programs into one disk image. That image is the same on a USB
stick, in a virtual machine and in the test machines.

This guide explains the **code**: what each piece does, why it is there, and which files to open. It assumes you can
run commands in a terminal, not that you know this code. Every chapter was checked against the code of one commit,
written at its bottom.

## The map {#map}

Each box is a chapter. Read it from the bottom up: each layer runs on the ones below it.

:::map
What you use | desktop, falken-apps, voice, voice-anywhere, calls, sync-and-sharing, everyday-tools, the-box
The assistant | assistant, guards, model-server
The system's one interface | osyr-cli
Who is at the keyboard | login-and-session, people-and-homes
Keeping it current and safe | updates, security-hardening, diagnostics
Starting the computer | boot-and-slots, install-and-first-start
Where it is made and checked | build-and-image, tests-and-bench
The computer | "processor, memory, disk", "screen, keyboard, sound, camera", "network"
:::

In words, from the bottom:

- **The image** is built on a build server from this repository ([[build-and-image]]) and checked by tests and a
  benchmark ([[tests-and-bench]]).
- **The disk** has two copies of the system, slot A and slot B, and a separate `/home`. [[glossary#grub|GRUB]] starts one slot; a new
  version goes into the other, so a bad update can always be undone ([[boot-and-slots]], [[updates]]). Installing
  to disk and the first start are in [[install-and-first-start]].
- **People** log in on a login screen; each person's home folder is encrypted with their own key
  ([[login-and-session]], [[people-and-homes]]).
- **The `osyr` command** is the one door to the system for both the person and the assistant: every action is
  `osyr <space> <command>`, and every answer is short JSON with a stable code ([[osyr-cli]]).
- **The assistant** is a loop around a language model: it reads your words, the model chooses a tool, fixed code
  decides whether that may run or must ask you first, and the result goes back to the model ([[assistant]],
  [[guards]]). The model itself runs in a separate server behind a guard ([[model-server]]).
- **What you use** sits on top: the [[glossary#sway|sway]] desktop, the Falken applications (Notes, Agenda, Mail...), the web browser (OSYR Browser,
  OSYR's own build of Firefox's code), voice
  (also from any window, [[voice-anywhere]]), calls, sync, and the many everyday commands. Programs that OSYR does not include go into a container, the box
  ([[the-box]]).
- **Between releases**, a scheduled job on the build server reviews every package of the image and, on Sunday nights,
  builds the safe base updates and boots the result; it never publishes ([[build-and-image#weekly]]; scripts of the project, not in the image).

## Six rules behind every decision {#principles}

These come from `docs/ARCHITECTURE.md`. When some code looks odd, one of them is usually the reason.

1. **The small model rules.** Everything is designed so that a small model (4 billion parameters) running on a
   computer's processor can do it well. Whatever needs a big model is an extra.
2. **The system speaks structured data.** The assistant works through `osyr ... --json`, never by reading the free
   text of Linux tools, where small models fail most.
3. **Knowledge goes in the weights and the documentation, not in the prompt.** The fixed instructions given to the
   model are kept short; details are looked up with a tool (`osyr doc`, a command's `--help`).
4. **Security lives in the system.** A read-only system, A/B slots, questions and blocks are enforced by code, not
   asked of the model politely.
5. **Everything is verifiable.** Every feature comes with test cases and a check of the final state. Those are also
   the benchmark and the training data.
6. **One image, everywhere.** The computer, [[glossary#qemu|QEMU]] and the training machines run the very same image.

## Where things are in the repository {#layout}

| Path | What is there |
| --- | --- |
| `configs/osyr_x86_64_defconfig` | Buildroot's list of what goes into the image |
| `package/` | our own Buildroot packages: programs Buildroot does not have (greetd, llama-cpp-asr, the call helpers...) |
| `browser-build/` | the recipe that builds OSYR Browser from Firefox's code, run apart from Buildroot |
| `board/osyr/` | the kernel settings, GRUB, the disk layout and the scripts run after the build |
| `board/osyr/rootfs-overlay/` | **everything OSYR adds to the system**: the `osyr` command, the assistant, services, settings |
| `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/` | the Python package behind the `osyr` command; most of the logic is here |
| `board/osyr/rootfs-overlay/usr/lib/falken/` | the Falken applications |
| `sfu/` | the group-call forwarder, in Go, that runs on the server |
| `scripts/` | publishing, signing, the servers of calls and sync, previews |
| `tests/` | the tests (`make test`), with stand-ins for hardware and services in `tests/doubles/` |
| `bench/`, `sandbox/` | the assistant's benchmark and its disposable test session |
| `docs/` | plans and decisions; `ARCHITECTURE.md` and `SECURITY.md` are the main ones |
| `web/` | the website at ccmai.org/osyr |

:::note
**How paths are written in this guide.** A file of the overlay is shown as it is on a running OSYR: `/usr/lib/osyr/osyr/cli.py`
is `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py` in the repository (point at a link to see the full path).
Every file name is a link to the file on GitHub. Other paths, like `scripts/publish.sh`, are relative to the top of
the repository.
:::

## Words you will meet everywhere {#words}

- **Slot**: one of the two copies of the system on the disk (A or B).
- **Space**: the first word after `osyr`, a group of commands (`osyr net`, `osyr box`, `osyr people`).
- **Tool**: something the model may ask to run: the `osyr` command, the shell, a Falken application's capability.
- **Guard**: fixed code that decides whether a tool call runs, asks you, or is refused.
- **Provider**: where the model runs: the local model, or a remote server you added.
- **Person**, **administrator**: an account of the computer; an administrator may add people and update the system.

The rest are in the [[glossary]].

## How to read this guide {#how}

- **The pieces** explain one part each: why it exists, how it works, and its files. Read the ones you need.
- **What happens when…** follows one event across several pieces, step by step, naming the program and the file that
  acts at each step. A good first one: [[when-you-log-in]].
- **Reference**: every `osyr` command with the code that implements it ([[commands]]), and the [[glossary]].

The guide never replaces the code: when they disagree, the code is right, and the chapter is out of date (the date
of its check is at the bottom of each page).
