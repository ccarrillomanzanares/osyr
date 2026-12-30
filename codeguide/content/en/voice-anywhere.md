---
id: voice-anywhere
title: Voice anywhere: the window in front and the floating prompt
short: Voice anywhere
summary: How push to talk, conversation mode and a floating prompt (Super+A) reach the assistant from any window: the window in front frozen by the system, the front tool, questions asked where the person is, and turns that leave the desktop as it was.
order: 135
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ask.py
  - board/osyr/rootfs-overlay/usr/bin/osyr-ask
commit: 981e7eb9
---

## Why this piece exists {#why}

The assistant lives in a chat window on the first workspace. Until v0.70.0 a person who spoke with push to talk from
another window got a spoken answer, but any question the assistant had to ask ("may I do this?") could only be
answered in the chat's terminal, and some tools moved the person to another workspace. A person who cannot speak or
hear had no way to ask at all without going to the chat.

This piece makes the assistant usable from any window, in four parts:

1. **The window in front** is recorded by the system when a request starts, never named by the model.
2. **The `front` tool** lets the model look at that window, only when the person refers to the screen ("this mail",
   "what I have here"), and only through the application's own reader and its rules.
3. **The floating prompt** (Super+A) is a small window over any other one, where the person types to the assistant and
   reads its answers: the same conversation as the chat.
4. **Away turns stay put**: a request made while the person is not in the chat changes no desktop and no focus unless
   the person asked to see something.

Everything still happens in the chat process (`osyr-chat`, [[assistant]]): it is the only place where the
conversation lives. The voice itself is explained in [[voice]].

:::why
Every part follows one rule: what the system knows (which window had the focus, which keys the person pressed) is
trusted; what a page, a mail or the model says is not. So the window is frozen from sway's own events, the tool has
no arguments, and a question is answered only by a key the person presses in a window the chat started.
:::

## The window in front {#front}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py}} holds the record. Its
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#Watcher}} is a thread of the chat that runs
`swaymsg -t subscribe` and keeps, at every moment, the last focused window that is neither the chat's nor the floating
prompt's (their pids are left out). When a request starts, the chat copies that window into it (`Watcher.freeze`):

| Request | When the window is frozen |
| --- | --- |
| push to talk | at the key press: `osyr-voice start` sends the chat `FRONT_SIGNAL` (`SIGRTMIN+6`) |
| conversation mode | at the start of each utterance (`Talk`'s `on_speech`, [[voice#talk]]) |
| the floating prompt | when Super+A opens it |
| typed in the chat | at Enter |

The frozen record (`Snapshot`) names the window by sway's container id, its pid with the pid's start time, and its app
id. When it is read later and any of the three differs, the answer is `FRONT_GONE`. A program can at most make the chat
freeze sway's real focus at that moment; nothing can write a window into the record.

`front.is_away` decides whether a request is an **away** one: a voice, heard or prompt request whose person was not in
the chat's window when it was frozen. Typed in the chat is never away. The chat alone on the screen counts as being in
the chat (`query_both` says so even when there is no other window), and when sway cannot be asked at all the person is
taken to be in the chat: never the prompt by default.

### The frozen window in the chat's commands {#front-env}

New in v0.72.0. The frozen window ([[glossary#front-window-freeze]]) also answers "move this window to
desktop 2". Before each `osyr app` command, `osyr-chat` puts the window of the request into the command's environment as
`OSYR_FRONT_WINDOW` (`FRONT_ENV`; it is removed first, so an old value never stays). The value is made by
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#to_env}}: the container id, the pid, the pid's start time and
the app id or X11 class, as JSON, never a title, or `none` when there was no window. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#from_env}}
reads it back as a `Snapshot`, and `still_there` checks again that the id, the pid, its start time and the app id are
all the same before `osyr app move front` or `osyr app where front` ([[the-box#desktops]]) touches anything; if not,
the answer is `APP_FRONT_GONE`. The live focus is never used from the chat: by the time the command runs it may be the
chat's own window. Outside the chat (a terminal command) the variable is absent and the live focus is used, the
terminal's own windows left out. `osyr-chat` removes the variable again as soon as the call has ended (`_run_osyr_args`), so nothing else it starts inherits it, and `app run` keeps it out of the programs it starts.

## The `front` tool {#front-tool}

The chat always offers the model a `front` tool. It takes no arguments and is meant for sentences that refer to the screen.
The chat's `tool_front` calls {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#describe}}, which works in
this order:

1. No frozen window (the person was in the chat): `FRONT_NONE`. A second call in the same turn: `REPEATED`.
2. The screen is locked: `FRONT_LOCKED`. Something private is on the screen (the vault's window, a password shown, a
   secret, a call's video; the codes of `passwords/onscreen.py`): `FRONT_GUARDED`.
3. The window has gone or changed: `FRONT_GONE`.
4. `classify` sorts the window: OSYR's own (the vault, the secret window, a call's video, the meeting question, a
   floating prompt the chat did not start, any `osyr-` or `falken-` id that is not proven to be what it names, the
   browser's ids aside) is never read (`FRONT_OWN`); a terminal is never read (`FRONT_TERMINAL`); a window of the box or
   of another program has no reader (`FRONT_NO_READER`). A window with one of the browser's app ids is the browser; any
   program may claim such an id, so step 5 checks which process it is.
5. A Falken view (a window an application opened to show something) is read again through that application's own read
   capability. The browser is read through `browser tabs` and `browser read`, only when the browser window looked at
   last, as the browser's link knows it, has the same process as the frozen one. The tab's title must also be the start
   of the window's title; without your yes to see the list of tabs there is no title to compare before the read, so it is
   checked after it, and on a mismatch the text is thrown away (`FRONT_MISMATCH`; a private window has no current tab).
   Like any read of a page it needs your yes ([[assistant#after-firefox]]); without it the answer is `FRONT_NOT_ALLOWED`.

Step 5 never reads the window itself: sway's tree, `/proc` and a view's request file only say **which** window it is.
The content comes from `run_app` ([[assistant]]), so every rule of an application call applies: the question for a
remote provider, the send question after a vault fill, and the outside-content mark at the end of the result, which
taints the turn. A program's title is given only to a local model, marked as outside content, and never a browser's.

Every call leaves a dim line in the chat, also in the prompt and in the away notice (`visible_line`):
`[looked at: Mail]`, `[looked at: a terminal (not read)]`, `[could not look: the screen is locked]`. A look the person
did not ask for is seen. The trace keeps codes only, never a title or a page's text.

The `front` tool is refused in a turn that has already read outside content (a mail, a page, a note: the agent's
`sess.read_outside`, also in a conversation-mode turn): the answer is `FRONT_AFTER_OUTSIDE` and the line
`[not looked at: this request already read outside text]`. A look at the screen must come from the person's own
words, not from a text the model has just read.

## Away turns leave the desktop as it was {#away}

When a turn is away, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#Agent.application_env}} gives every application call `FALKEN_STAY=1` in its
environment (never inherited from the chat's own). OSYR Browser then opens and switches tabs without moving the
person to its workspace, unless the call says the person asked to see it (`screen=true`; [[falken-apps]]).
`osyr app run` brings the person back to the workspace they were on when a program fails to start ([[the-box#app]]).
The Super+Space answer is spoken as before; with the prompt closed, an away voice turn also shows two calm notices
(`ask.notice_heard`, `ask.notice_answer`). These notices carry no words of the conversation (a notice travels on a
command line other accounts can read): the first says "OSYR heard you.", the second "Answer ready: Super+A shows it.",
with at most OSYR's own name of the application the `front` tool looked at (`[Mail]`, never a title). During a screen
share, a screen recording or behind the lock, the first is not shown and the second carries no name.

## The floating prompt {#prompt}

Super+A runs `osyr-voice ask`, which sends the chat `ASK_SIGNAL` (`SIGRTMIN+7`). With no chat open, a notice says so.
The chat's {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ask.py#Server}} then opens the window, or focuses the
open one:

1. It refuses while the screen is locked, and closes the window when the lock comes up.
2. It ends a full-screen window first (`end_fullscreen`), so the prompt is never hidden under a page that draws a fake
   one, and the bar shows `● ASK` while the real prompt is up (`osyr-status` asks `ask.live_window`).
3. It makes a socket in the hidden runtime folder (`$XDG_RUNTIME_DIR/osyr/`, 0700) and a random token, writes the
   token in a 0600 file there, and starts {{file:board/osyr/rootfs-overlay/usr/bin/osyr-ask}} in a foot window (app id
   `osyr-ask`) with only that file's path in its environment (`OSYR_ASK_TOKEN_FILE`), never the token and never on its
   command line. The window reads the file once and removes it (`_take_token`), so nothing foot starts later has it.
4. It accepts one peer only: a process of the same user, under the foot window it started, that says the token
   (compared in constant time). Anything else is closed and traced.

The window shows the last three exchanges (`HISTORY_EXCHANGES`), then the turn as it is written. Each typed line is
queued for the chat as a `prompt` message (`Server.line`) and treated as the person's typed words. A line that looks
like a password is refused and not sent. Only some chat commands work there (`SLASH_OK`: `/new`, `/talk`, `/look`,
`/stop` and a few more). `/stop`, Ctrl+C in the prompt (sent as `/stop`) and `/talk off` act at once, as in the chat,
and are never queued (`control_line` in `osyr-chat`). The others, and every password or
secret, need the chat's own window, and the prompt says so. Text sent to the window is cleaned twice (by the chat and by
`osyr-ask`): only printable characters reach the terminal, never a control sequence, markup or a link. Escape on an
empty line closes it. Text pasted into it is one line and never sends itself, and Ctrl+Z and Ctrl+Y undo and redo what you type ([[desktop]]).

## Questions go where the person is {#questions}

The chat's `where_person` decides where a consent question is asked: in the chat's terminal while the chat's window
has the focus, as before; otherwise in the floating prompt (`ask_in_prompt`, opened if needed), with the password
vault's key rule ([[everyday-tools]]; keys typed or pasted before the question are dropped first):

- one random letter per choice (`KEYS`; never Y, N or other letters easy to press by habit);
- a letter counts only pressed alone, after the window had the focus and 2 seconds without keys;
- Escape is no, and any other key pressed alone is no (`wait_alone(other=True)`; the vault's own window keeps its
  rule), so a letter cannot be found by trying keys; 60 seconds without an answer (`QUESTION_WAIT`) is no too. A
  question refused by another key or by the time limit is not asked again in that request (it is answered no until
  the person's next request, `Server.new_turn`);
- typed text never answers, and neither does a voice: conversation mode says only the fixed words "A question is
  waiting in a window on the screen."

The question's text, which may carry a command or a page's words, is drawn in a block whose every line starts with
`│ `, at most 8 lines (`QUESTION_LINES`); the choices are OSYR's own lines outside it, so a text cannot draw a choice.
Typing during a question answers nothing; the prompt says a question is waiting. After the answer, a prompt opened
only for the question closes, and one that was open gives the focus back to the window that had it. The chat's
terminal prints where the question went and the answer.

## What this does not do {#limits}

- The model never chooses the window it reads, and it reads at most one window a turn.
- Terminals, the box's windows, OSYR's own windows and the lock screen are never read; a private window of the browser has no
  current tab and is not read.
- Code the person says yes to (a script, an interpreter) runs as the person and could still type into the prompt or
  signal the chat; the shell guard refuses such lines from the assistant itself and asks about the rest ([[guards]]).
- Some behaviour needs a real desktop to check (a question while the person types in a page, a long answer in the
  prompt); `docs/VOICE-ANYWHERE.md` lists it.
