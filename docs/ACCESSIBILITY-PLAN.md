# OSYR — Accessibility plan

8 Dec 2026. Approved by the owner: a screen reader, zoom and high contrast. This page answers the design questions,
says what the first part builds (`osyr a11y`, in v0.47.0) and what is left for later.

## The idea in one paragraph

OSYR is used by voice and keyboard already, so accessibility starts from what is there: the voices (Piper and
eSpeak), push to talk, the assistant and sway. A person who sees badly must be able to (1) have what is on the screen
read aloud with one key or by asking, (2) make everything bigger and (3) switch to high contrast, and all three must
stay after a restart. **What is read aloud goes from the screen to the voice and never to the model**: the assistant
asks for a reading and gets back counts (how many characters, where they came from), never the text. So a page or a
mail on the screen cannot give the assistant orders through the screen reader, and nothing read leaves the computer.

## 1. Reading aloud

### What can be read, and how

| Window | How its text is taken | State |
|---|---|---|
| The chat's answers | already spoken (`/speak on`, push to talk, conversation mode) | done before |
| Any terminal (foot), the chat itself | foot's own `pipe-visible` binding: foot hands the visible text to `/usr/lib/osyr/osyr-a11y-take`, which keeps it in a private file of the session (`$XDG_RUNTIME_DIR/osyr`, 0600) for a moment, named after a nonce the reading leaves in `a11y-want` (a late file of an earlier reading is never read as this window's; with no reading waiting the text is dropped) | **built** |
| Falken views (`falken-view`) | they are foot windows started with the system's `foot.ini`: the same binding | **built** |
| OSYR Browser (`osyr-browser`), v0.77.0 | a picture of its window, read by the local vision model, as for any other program (below). The page's own text is not used yet (the browser of earlier versions was read as text) | **built**, slow; open point ([FIREFOX-MAIN-PLAN.md](FIREFOX-MAIN-PLAN.md)) |
| The text the person selected, in any program | the Wayland primary selection (`wl-paste --primary`) | **built** |
| Anything else (programs of the box, Xwayland) | a picture of that window (`grim -g`) and the **local** vision model asked to write out its text, in the background. No picture while the screen is not to be pictured (the vault's window, a password shown, a page of a site the vault filled): `A11Y_HIDDEN` | **built**, slow (tens of seconds on a laptop CPU); never with a remote provider |

How the key reaches foot: `osyr a11y read` focuses the window (and gives the focus back as soon as the key is pressed), and `wtype` presses
one key that no keyboard has, `XF86Launch9`, bound in `/etc/xdg/foot/foot.ini` to `pipe-visible`. foot takes the
key itself; the program in the terminal never sees it. If a foot window runs with another settings file (a person's
own), the key does nothing: harmless. No Ctrl+Alt combination is used (Ctrl+Alt+F*n* changes the console).

Which window is read: the focused one. When the assistant asks for it (a command of the chat, `OSYR_CHAT_SESSION`),
the chat window is skipped when another window is visible: "read me what is on the screen", typed in the chat, means
the window beside it (the one focused last on the same workspace, then other visible workspaces). Only the chat
there: the chat is read.

The text is cleaned before it is spoken: box-drawing and runs of symbols out, lines with no letter or digit out, at
most 8,000 characters (about seven minutes). It is read in the language the person speaks (`voice.usual_language`).

**While a reading is on, nothing else cuts it**: the chat's spoken answer (`voice.speak` without `wait`) is skipped
until it ends; a reminder waits for it up to 30 s, as it waits for any voice. Super+Escape, `osyr a11y stop`, a press
of Super+Space (the person wants to speak) or a new reading stop it. In conversation mode (`/talk`) the reading plays outside the echo
canceller, so what the microphone hears while it lasts is dropped, never sent as the person's words, and the mode's
own voice waits for the reading to end (`talk.screen_reading`).

### Is AT-SPI / Orca realistic on this image?

Not now. Buildroot has `at-spi2-core` (GTK 3 pulls it in), but there is no Orca package (Python, PyGObject,
GStreamer, speech-dispatcher, a large tree) and, more to the point, Orca on Wayland needs the compositor to hand it the
keyboard (GNOME's new accessibility protocols): sway has none, so Orca's own keys would not work. Programs in the box
could install Orca from Debian, with the same limit. The plan therefore puts the effort where OSYR's own windows are
(foot, Falken views, the browser) and uses the vision model as the fallback. Revisit when sway or wlroots gets an
accessibility keyboard protocol.

### Falken applications

Their windows are foot terminals, so `pipe-visible` reads them today, part numbers included ("3. buy milk"). Later
(Falken repository): a view could hand its text in reading order with what each part is (a heading, a list item,
selected), which reads better than the screen's lines.

## 2. Zoom, contrast and font

- **Zoom: sway's output scale.** `osyr a11y zoom in|out|reset|<1-3>` multiplies every screen's own scale (1, 1.25,
  1.5, 1.75, 2, 2.5, 3). Everything grows: text, windows, the bar. The scale each screen had in this session is kept
  in `$XDG_RUNTIME_DIR/osyr/a11y-base.json`, so the zoom is always that base times the factor, and `osyr ui display
  scale` changes the base. Applied again at every start and reload of sway (`exec_always osyr a11y apply`).
  A **magnifier** (a lens that follows the pointer) does not exist for sway; `wl-mirror` (in the image) could
  mirror a region in a floating window: later, if zoom of the whole screen is not enough.
- **High contrast.** `osyr a11y contrast on|off`: white and yellow on black, borders of 3 pixels, a yellow focused
  window. Sway: a file of its own, `~/.config/sway/config.d/40-osyr-a11y.conf`, written only from fixed text and
  numbers, then `swaymsg reload`. foot: the high-contrast palette is foot's `[colors-light]` in the system's
  `foot.ini`; foot switches every open terminal on SIGUSR2 (SIGUSR1 back), and new terminals start in it
  (`-o initial-color-theme=light`). Only a foot that already handles SIGUSR2 is signalled (its bit in `SigCgt`
  of `/proc/<pid>/status`): one still starting would be ended by it, and its age says nothing, since `osyr-term` execs
  foot; `apply` at login signals none. Notifications: mako's mode `a11y-contrast` (`makoctl mode`).
- **Bigger font.** `osyr a11y font bigger|smaller|reset|<8-32>`: the terminals' size (foot `-o font=...`) and the
  titles' and bar's (sway `font`, in the same file). Terminals open from then on; the ones open now keep theirs
  (Ctrl and + in foot, or zoom).
- **Persistent.** `~/.config/osyr/a11y.json` (`zoom`, `contrast`, `font`), read strictly (a value out of range is the
  default). The terminals are started by `osyr-term`, which adds foot's `-o` options only when a setting is not the
  default, and only after `foot --check-config` accepts them: a foot that refuses an option never leaves the person
  without the chat window. Never a `foot.ini` from the home folder (the reason the session passes `-c`).

## 3. Keys and voice

| Keys | What |
|---|---|
| Super+R | read the window aloud |
| Super+Shift+R | read the selected text aloud |
| Super+Escape | stop reading |
| Super++ / Super+- / Super+0 | zoom in, out, back to normal |
| Super+Ctrl++ / Super+Ctrl+- | bigger or smaller font |
| Super+Ctrl+C | high contrast on or off |

From a key nobody sees the terminal: a failure is said aloud and shown as a notification (`--from-key`).

By voice, through the assistant ("lee lo que hay en pantalla", "más grande", "contraste alto"): nothing matches
words (ARCHITECTURE, "No fixed phrases"); the model chooses `a11y read`, `a11y zoom in`, `a11y contrast on` from one
line of the osyr tool's description: **83 tokens**, measured on 8 Dec with the 4B's own template (the image's
llama-server, `/apply-template` + `/tokenize`): without applications 2,583 → 2,666 with the shell, 2,279 → 2,362
without it; with the applications as shipped (`named`) 5,712 → 5,795. The prompt was already over the 2,100 limit
before this line.
`a11y` commands run without a question: they show or change only how the person sees the screen, and a key undoes
them. How often the model gets it right is measured by the bench families below.

## Traces and privacy

Every `osyr a11y` command leaves its line in `tools.log` (the CLI does it) with a detail of counts and fixed words
only: `source=terminal chars=1834 lines=41`, `zoom=1.5`. Never the text read, a window title or a file name. The
take file is deleted as soon as it is read.

## Built in the first part (v0.47.0)

- `osyr/a11y.py`, `osyr a11y status|read [--selection]|stop|zoom|contrast|font|apply`.
- `osyr-term` (the session's terminal), `osyr-a11y-take`, `foot.ini` (`[colors-light]`, the binding), the bar's id
  (`osyr`), mako's mode, the sway keys, `exec_always osyr a11y apply`.
- `voice.speak`: a reading is not cut by the chat's answer; `limit` of characters.
- The chat: the `a11y` line of the osyr tool, `a11y` among the commands that need no question.
- `osyr app` and the Falken views start their terminals with the same settings (`a11y.foot_command`).
- help.md "Accessibility", `tests/a11y_cases.py`, a `[a11y]` section in `tests/vm-checks.sh`, bench families
  `a11y-<read|selection|bigger|contrast|stop>-<es|en>` with 12 wordings each and the check `a11y ...`.

## Later

1. Reading by parts: next screen, previous, the whole scrollback (`pipe-scrollback`), the line under the cursor.
2. Falken views handing structured text; the browser window through `browser read`.
3. A magnifier lens (wl-mirror), the open terminals' font. (The lock screen and the menus in high contrast: done with the
   look, 10 Dec 2026, [LOOK-PLAN.md](LOOK-PLAN.md).)
4. Reading speed (`espeak -s`, Piper's length scale) as a setting.
5. Orca when sway can give it the keyboard.

## To check on real hardware (or in QEMU with a session)

- foot 1.26 takes `initial-color-theme=light`, switches on SIGUSR2, and runs `pipe-visible` on `XF86Launch9` sent
  by `wtype` (the `[a11y]` section of `vm-checks.sh` checks the last two).
- `swaymsg reload` with the a11y file: the bar found by its id `osyr` (no second bar), colours and borders.
- Fractional zoom (1.25, 1.75) on the HP 15s screen: sharp enough? Xwayland programs will be blurred.
- The vision fallback's time on the HP 15s and whether its text is good enough to listen to.
- A long reading with Piper on the A8 (espeak may be the better voice for reading).
