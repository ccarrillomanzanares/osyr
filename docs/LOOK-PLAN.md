# The look: a more professional desktop, with the same philosophy

Approved by the owner on 10 Dec 2026 from a sketch (dark and light palettes, a thin bar on top, Inter for the interface,
gaps, one accent colour), on one condition: OSYR's and Falken's philosophy stays intact. Branch `look`, from `v051`.
Previews of the real configuration files: [look/](look/) (`dark.png`, `dark-green.png`, `light.png`, `light-orange.png`,
`contrast.png`, `classic.png`), made by `scripts/look-preview.sh`.

## 1. The philosophy, and where it is written

- **Keyboard and voice first; the screen is where you look, confirm and choose.** The agent console is the main
  screen and applications open in other workspaces ([ARCHITECTURE.md](ARCHITECTURE.md), "Voice, vision and the WarGames
  interface"). Falken: "intent first, interface on demand"; a view does not edit, every change is asked of the agent
  (Falken MANIFESTO, principles 1 and 8).
- **Applications never draw.** "An application draws nothing … Only the terminal's own colours are used: bold, dim,
  italic and reverse" (`falken/view.py`); the system presents views once for every application (MANIFESTO, "Fewer
  layers", principle 11).
- **Small and light.** "Fewer layers is not an aesthetic preference: it is what lets a complete system, with a local AI
  agent, run on a years-old laptop" (MANIFESTO); target 16 GB laptops running the 4B (CLAUDE.md,
  [TRAINING-PLAN.md](TRAINING-PLAN.md)).
- **Everything leaves a trace, errors are shown** (tools.log, [TRACES.md](TRACES.md)); nothing private in it.
- **Accessibility is not optional**: high contrast, zoom, a bigger font and the screen reader keep working
  ([ACCESSIBILITY-PLAN.md](ACCESSIBILITY-PLAN.md)).
- **The identity**: the WarGames film inspires OSYR's look (MANIFESTO, the name Falken; ARCHITECTURE.md). Kept: the
  classic look is today's exactly, and the accent list has `phosphor`, the WarGames green.
- **Privacy signals are never quiet**: the camera, the microphone and calls show on the bar first and in red, in
  every look, high contrast included (`ff6060` on black, 7:1) (osyr-status; [SECURITY.md](SECURITY.md)); the red
  recording band cannot be turned off. No accent is red, so red keeps meaning only that.

## 2. What changed, and how each change keeps to it

| Piece | Change | Why it keeps the philosophy |
| --- | --- | --- |
| Looks | `osyr ui theme dark\|light\|contrast\|classic`, `osyr ui accent <name>` (`osyr/theme.py`), settings in `~/.config/osyr/theme.conf`; also asked of the assistant in any language (one line in the `osyr` tool, no question: colours only, undone by asking again) | Keyboard and voice: a command and a sentence, no settings panel. Traced like every command (`ui theme`, `theme=… accent=… applied=…`); an unknown name is an error with its hint (`UI_UNKNOWN_THEME`, `UI_UNKNOWN_ACCENT`) |
| Fixed text only | Every file written (sway, foot options, mako modes, swaylock options) comes from the tables of `theme.py`; nothing typed reaches a file. Programs keep the system's own configuration files (`foot -c /etc/xdg/foot/foot.ini`, `swaylock -C /etc/…`, `mako -c /etc/…`), as before | Same rule as `osyr a11y`'s file: no new way for a program to change the session's settings |
| sway | Default look in `/etc/osyr/theme/sway.conf` (its generated part checked by the tests); others in `~/.config/sway/config.d/30-osyr-theme.conf`, read before the accessibility's `40-…` so high contrast always wins. Gaps 8 px (none with a single window, `smart_gaps`), 2 px borders, the accent on the focused window, Inter SemiBold titles | sway cannot round windows: gaps and thin borders give the "cards" of the sketch. Mako's notifications are rounded (10 px) |
| The bar | On top, 26 px at Inter 10, taller with a bigger font (`osyr a11y font`, `theme.bar_height`); swaybar's JSON blocks (pango): camera/microphone/calls in red first, a dot and "Assistant ready / starting / off / Assistant: <provider>", network, volume, battery, date and time; the chat's context only from 75 %, the CPU only hot or slowed, memory only under 1 GB. Seven languages, the short labels too (`theme.BAR_WORDS`: Wi-Fi/WLAN, Vol, Bat/Akku, CAM/CÁMARA...). Classic keeps the one line of before, word for word | Same process (`osyr-status`), same 5 s cycle and the same immediate redraw on SIGUSR1: formatting a redraw takes ~11 µs. A provider outside the computer is still named on the bar |
| Terminals | foot's `[colors-dark]` is the dark palette (16 colours readable at 4.5:1 on the panel, tested), cursor in the accent, 12×10 padding, JetBrains Mono 11 with DejaVu Sans Mono after it (since 11 Dec 2026; `theme.foot_font`). Other looks: `-o colors-dark.…` from `osyr-term` (only if `foot -C` accepts them, as the accessibility's). The same options reach every terminal OSYR opens (`a11y.terminal`: the QR code, the vault, a meeting's question, a translation), so in the classic look all of them are exactly v0.51's. Terminals already open are recoloured at once by the standard colour sequences (OSC 4/10/11/12) written to their own terminal | JetBrains Mono (+300 KB, OFL) as in the approved sketch; DejaVu Sans Mono stays for the characters it lacks (the views' ☐ ☑) and alone in the classic look; `osyr a11y font` keeps the look's font at the new size. High contrast is still foot's `[colors-light]`, switched by SIGUSR2/SIGUSR1 |
| Falken views | `FALKEN_VIEW_STYLE=framed` (`falken/view.py`, set by `osyr` except in the classic look): the status beside the title, a dim rule under it and above the footer, the footer's keys in bold. The body does not move, the default frame is unchanged (Falken's own `tests/test_view.py` pass) | Still only bold, dim, italic and reverse: the view follows the terminal's palette, so every look and high contrast apply to it; applications get no drawing power. In the Falken repository too (branch `view-framed`, with its test, merged into Falken's `main` for v0.52.0); `usr/lib/falken/VERSION` names the Falken commit copied and `tests/theme_cases.py` fails if a sync loses it |
| Notifications | mako: Inter 10, rounded, the bar's colour; modes `theme-light`, `theme-classic`; the accessibility's mode stays last | The red of a critical notice, the camera and a recording stays in every look (a deeper red on light) |
| Lock (laid out as the login screen since 10 Dec 2026: logo, "CCMAI", the login name, a ring of radius 44 where the login screen has its field, version, lock time with the date in the person's language and the network; light is warm ivory; `docs/look/lock-*.png`) | `/etc/swaylock/config` is the dark look; `/etc/osyr/theme/swaylock-{light,contrast,classic}.conf`; osyr-idle picks it (`lock_look`, fixed names only, its accent table checked against `theme.py`); the lock picture in the look's colours with Inter. The ring while nobody types is at least 3:1 on the ground (`theme.LOCK_RING`) | The lock in high contrast was point 3 of the accessibility plan: done. Nothing private on it, as before |
| Login screen (10 Dec 2026) | When a password is asked at start: full screen in the person's look (light: warm ivory ground and warm near-black text; dark; high contrast; classic green), the ccmai logo (the website's hexagon with a dot) in the accent with "CCMAI" under it, the user's name, the password field (one asterisk per character), the clock, the version and the network; messages in the person's language. `/usr/lib/osyr/osyr-greeter` in foot inside cage, run by greetd ([ARCHITECTURE.md](ARCHITECTURE.md) "Login"); previews `docs/look/login-*.png` by `scripts/login-preview.sh` | Terminal text and one picture, no toolkit; the settings come from a system copy the session writes (never the home); any failure gives the text login of before |
| Menus | `/usr/lib/osyr/osyr-menu`: wmenu with the look's font and colours (Super+D, Super+O, Super+V) | Any failure opens the menu in the classic colours |
| Recording band | Inter SemiBold, 26 px; still red (`#cc0000`, white text 5.9:1) and shown whenever something records | Unchanged rule: no key turns it off |
| First start | Each step's title in bold with "n / 6" and a dim rule (classic keeps the typed capitals) | Terminal attributes only |

**High contrast** stays the accessibility's switch (`osyr a11y contrast on`, Super+Ctrl+C): `osyr ui theme contrast`
turns it on over the dark or light layout, choosing another look by name turns it off. The accent shows in dark and
light only.

**Accents** (dark / light): blue `5b8def`/`3a68e0` (default; the light blue was `3d6fe6`, 4.3:1 on ivory, darkened to 4.7:1), green, teal, orange, pink, purple, amber,
phosphor (no red: it stays the privacy signals' colour). Each is at least 4.5:1 against the terminal's background, 3:1 against the bar, and the text over it
(dark ground or white, whichever reads better) at least 4.5:1 (`tests/theme_cases.py`).

### The light palette: warm ivory (12 Dec 2026, branch `ivory`)

The owner asked for the light look to be a warm ivory, like a cream paper, instead of cool white and grey. Same
structure, warm values (`PALETTES["light"]` in `osyr/theme.py`; every other file takes them from it or is checked
against it):

| Role | Was | Now | Contrast |
| --- | --- | --- | --- |
| Surfaces: terminal panel, login screen, lock picture | `ffffff` | `faf9f5` | - |
| Bar, notices, behind the windows | `ffffff` / `e9ecf1` | `f0eee6` | - |
| Active workspace / selection | `eef2fa` / `cfdcf7` | `e6e3d8` / `e3dcc8` | ink over both 12:1 or more |
| Text (ink) | `1b2029` | `1f1e1d` | 16:1 on the panel |
| Secondary text (dim) | `5a6270` | `6b6a64` | 5.2:1 on the panel, 4.7:1 on the bar |
| Lines and unfocused borders | `d5dae2` | `d9d6ca` | decoration only |
| Privacy red / errors | `c0392b` | unchanged | 5.2:1 panel, 4.7:1 bar |
| Lock ring while idle | `707a8c` | `8a877c` | 3.4:1 on the lock ground |

The 16 terminal colours keep their hues (all 1-6 at 4.5:1 or more on `faf9f5`; tested); only the black, the greys and
the bright black and white became warm (`1f1e1d`, `6b6a64`, `5a5953`, `3a3935`). Accents: every light variant still
passes 4.5:1 on the panel, 3:1 on the bar and its own text 4.5:1, except the blue (`3d6fe6`, 4.3:1 on ivory), now
`3a68e0` (4.7:1; white text on it 5.0:1); the others are unchanged. The dark look and high contrast do not change. The
wording is "warm ivory": no brand's name, logo or fonts. Previews: `docs/look/light*.png`, `login-light*.png`,
`lock-light.png`, remade with `scripts/look-preview.sh` and `scripts/login-preview.sh`.

## 3. Size and memory

- **Image**: +860 KB (Inter 4.1, one variable font, `package/inter-font`, OFL; fontconfig maps the name "Inter" to its
  family "Inter Variable"). Buildroot has no Inter: its Cantarell (0.0.25, 2016) and Inconsolata (2009, one weight) were
  the alternatives. Configuration and code: a few tens of KB.
- **JetBrains Mono** (11 Dec 2026, the sketch's terminal font, at the owner's go): +300 KB (2.304, the upright variable
  font only, `package/jetbrains-mono-font`, OFL-1.1, from the release zip; Buildroot has none). foot asks for
  `JetBrains Mono:size=11,DejaVu Sans Mono:size=11`, and fontconfig (`/etc/fonts/local.conf`) puts DejaVu Sans Mono
  right after it, then the colour emoji: DejaVu (already in the image, wide Unicode coverage) draws the views' ☐ ☑
  and takes its place if it is ever missing. Classic keeps DejaVu Sans Mono alone (`-o font=` from `osyr-term`), so
  it is still v0.51's terminal. Its lines are a little taller than DejaVu's (1.32 against 1.16 em): about five rows
  fewer on a 768-pixel screen (37 against 42 at size 11). Checked on the test laptop (v0.55, foot 1.26) with the font in the user's folder:
  fontconfig's order, and `foot -C` accepting every look's options and a bigger font; vm `[look]` checks it in the image.
- **RAM**: no new resident process. The bar is the same process; the font is memory-mapped and shared by sway,
  swaybar, mako and wmenu (under 1 MB of page cache). `osyr-menu` is a Python start before wmenu: ~60 ms and ~14 MB
  for that moment, freed when wmenu starts (exec).
- **CPU**: changing the look reloads sway once (as `osyr a11y` does); nothing polls the look.
- **Prompt**: +16 tokens (Qwen3.5-4B tokenizer, `llama-tokenize` on the `ui` line of the `osyr` tool before and after:
  18 → 34).

## 4. Tests and measurements

- `tests/theme_cases.py`: settings read strictly, contrast of every colour and accent, the system files equal to what the
  tables generate, classic equal to the v0.51 files, osyr-idle's choice of lock file, the commands with sway/mako
  recorders and their traces in tools.log, the bar's words and blocks in seven languages, the views' framed style
  (attributes only), the bench's checks. After the review of 10 Dec 2026 also: no accent is red, the privacy blocks red in high contrast,
  the bar's height with bigger fonts, the border restored after high contrast, classic terminals opened outside
  `osyr-term` equal to v0.51, the lock ring at 3:1, a theme and an accent changed at the same moment (both kept, no
  temporary file left), the view style seen from `osyr` in each look, and the lock picture with the interface font
  (Inter when `OSYR_TEST_INTER` or the system has it; it says so when it falls back). Updated: `a11y_cases` (the bar font follows the look), `settings_cases` (lock
  picture and swaylock options), `factory_cases` (the title is `heading`), `browser_cases` (`osyr-menu`).
- vm `[look]`: Inter found, foot accepts every look's options, light/classic/dark move the bar, traced.
- Bench: `look-light`, `look-classic`, `look-accent`, and since 11 Dec `look-dark` (back from light, the accent kept)
  and `look-both` (light and a teal accent in one sentence, from classic), in es, en (train and measure) and fr, ca, de, it, pt
  (`measure_only`, held out); checks `theme <name>`, `accent <name>` (`bench/verify.py`).

## 5. Not done, and why

- Rounded window corners and shadows: sway has none (SwayFX would be a fork of the compositor).
- Icons on the bar: words are clearer for the screen reader and need no icon font.
- The chat's own text keeps its current marks (dim, `>`): changing the chat's output was left for its own branch. Its
  start screen was redone on 17 Dec 2026 (section 6); the answers' text is unchanged.
- An open terminal keeps its font when the look changes (classic's DejaVu Sans Mono or the others' JetBrains Mono):
  colours change at once, the font with the next terminal opened.
- Live recolouring of an open terminal cannot change foot's dim blending: in a terminal opened in the dark look and
  switched to light, dim text is darker rather than lighter until it is opened again; a later high-contrast off puts
  back the colours it started with, then the look's are written again.
- The login screen's previews (`login-dark`, `login-light`, `login-contrast`, `login-classic`, `login-dark-orange`
  with the wrong-password message in French, `login-light-teal` in German) come from Alpine's cage and foot with the
  real `osyr-greeter`; its date is in English there (Alpine has no glibc locales; the image has the seven).
- Not built into an image nor seen on hardware: previews come from Alpine's sway 1.12 (the image's) / foot 1.28 (the image has 1.26) with the real files.

## 6. The chat's start screen (17 Dec 2026, branch `welcome`)

The owner found the old start unsellable: about 20 lines of commands, Spanish and English mixed, a raw error
("REMOTE AI vps NOT REACHABLE ([Errno -3] ...)") and "LOGON: osyr" for a person with another account. He chose design
B, "your day at a glance", as the default, and asked for two more to choose from, like the look.

| Screen | What it shows |
| --- | --- |
| `summary` (default) | "Good afternoon, <name>." with the date dimmed on the right; always three cards side by side (a thin rounded border, a small upper-case label in the accent, at most three short lines), also on a new, empty computer: **TODAY** the next two agenda entries ("19:30 Dinner with Luis", "Tomorrow 9:00 Dentist"), or "Nothing today or tomorrow" (the card reads only those two days) and a dim example request ('Try: "Put the dentist on Tuesday at five"'); **MAIL** the new mails of the local copy, or "Nothing new", and when it was last brought up to date ("Checked 17:32"), or "Not checked yet" when the copy was never brought up to date, or with no account "No mail account yet" and a dim "Add one: /mail account"; **THIS COMPUTER** the assistant that answers ("Assistant: VPS QWEN4 35B" for a remote provider, the name the bar shows; "Assistant: Qwen3.5 4B" for the local model, the short name of its file: the bar names no local model, it says "Assistant ready"), the network as the bar shows it ("Wi-Fi <network>", "Cable", "Offline") with the battery beside it when there is one, and the version, or the version and an update waiting; then "Shall I read it to you, or do we start with something else?" (only with appointments or new mail to read) or "What shall we do?" |
| `greeting` | "Hello, <name>.", "I am this computer's assistant. Tell me what you need, in your own words.", a label TRY ASKING ME and four example requests in bordered chips that wrap |
| `brand` | OSYR in five-row block letters in the accent, centred; "Your computer, with an assistant that lives inside it."; "It understands what you ask and does it right here." and, only when strictly local (below), "Your conversations stay on this computer."; then only the claims that are true now: Local model (strictly local), Encrypted disk (the home has its own fscrypt key, or sits on a dm-crypt volume), No online account needed (always: OSYR asks for none; mail and an outside assistant are the person's own choice); then "Hello, <name>. What shall we do?" |

Under the prompt, one dim footer line: a dot and who answers now (the dot's colour is the bar's rule, `ai.dot_tone`: green when the local model is ready and no outside provider is set up (`ai.local_only()`), amber for an outside provider, a second provider (words "+ server") or a model still loading, red when the assistant does not answer; the footer makes no network call, so it is red only when the chat fell back to the local model; high contrast: one yellow dot; classic: plain bold), "Assistant on this computer" (also on a fallback
to the local model, whose name only the card gives) or, for a remote provider, "Assistant: <provider and model>", the
same name the bar shows ("VPS QWEN4 35B": `ai.assistant_label`, one function for the footer and the card, built on the
bar's `ai.remote_label`; until 17 Dec 2026 the footer said "Assistant: vps" under a bar that said "VPS QWEN4 35B"); the greeting adds "conversations stay on this computer" only when
strictly local; on the right "/help everything · Super+Space talk" (and "· Super+F1 help" on greeting and brand), keys
dropped from the end when they do not fit. It is drawn under the prompt on a real terminal (written below, the cursor
taken back up) and erased once the first message is sent: the cursor goes back up the rows the prompt and the typed
line took (counted in the terminal's columns at that moment), clears from there down and writes the line again, so a
first message that wrapped over the footer's row leaves nothing of it. On a dumb terminal or a pipe (the bench) it is a
plain line before the prompt.

**Strictly local** (`strictly_local()` in osyr-chat, reviewed 17 Dec 2026): the configured active provider is the local
model, there is no second provider (`aiconf.second()`, which also counts the only outside provider configured when no
second was chosen), and the chat is not on the local model because the outside one failed at the start. Only then does
any screen say that things stay here (the footer's claim, the brand's sentence and "Local model"). With a second
provider the chat may send a conversation out, so nothing is claimed; the footer still names who answers now.

- **The setting**: `osyr ui welcome summary|greeting|brand`, and with no value the current one and the choices
  (`osyr/welcome.py`). Per person in `~/.config/osyr/welcome.conf` (`WELCOME=`), read strictly: anything else is the
  default. Traced like the look (`welcome=<name>`); an unknown name is `UI_UNKNOWN_WELCOME` with its hint. Asked of the
  assistant in any language too: one item on the `ui` line of the `osyr` tool (`| ui welcome
  summary|greeting|brand: the chat's start screen`: a dozen tokens or so more in the fixed prompt, not measured
  with the model's tokenizer) and no question, like
  the theme. Bench families `welcome-greeting` and `welcome-summary` (es, en; fr, ca, de, it, pt measure-only), check
  `welcome <name>` (`bench/verify.py`).
- **The classic look** keeps its typed banner and a film quote before whichever screen, with the real login name
  ("LOGON: <login>"); the other looks have no banner and no quote.
- **The name**: the account's full name (the first field of its comment in `/etc/passwd`), else the login name with a
  capital, never for the USB stick's `osyr` or `root`, whose comment is the image's "OSYR user" (then "Good
  afternoon."). OSYR has no separate display name yet. The installer carries `welcome.conf` from the stick with the
  look (`osyr/carry.py`, a known name only).
- **Only local data, within 0.5 s**: each card is read in a thread of its own, started when the chat starts (so it
  overlaps with the wait for the model or the remote provider); what is not ready 0.5 s after that
  (`OSYR_WELCOME_BUDGET`) is left out. TODAY reads `~/Calendar/agenda.ics` through the Agenda application's own reader
  (`osyr/remind.py agenda_app`); MAIL counts the unread mails of `~/Mail/Inbox` copied in the last 3 days (Maildir
  flags and file times, as the morning brief counts "new") and reads the last copy's time from Mail's index; THIS
  COMPUTER is `osyr/power.py battery()`, `osyr/login.py osyr_version()` and, for an administrator, the daily update
  check's answer (`/var/lib/osyr/update-notified` newer than the installed commit) or the restart an update asked for.
  "Update available: /update" only on an installed computer, where `/update` brings either a code update or the new
  image (`update.code_notify`'s own distinction); on the USB stick, where the new version may need a new image, it says
  "New OSYR version available" and offers no command. The agenda reader keeps up to 12 entries of today and tomorrow
  (the card shows the first two). A malformed or unreadable Mail index only drops the "Checked" line, never the count.
  THIS COMPUTER also names the assistant: `ai.assistant_label` of the provider the chat uses when the screen is drawn
  (after a fallback, the local model), the local model's short name read from `llama.conf` (`MODEL=`, else the
  image's own model), never asked of the server; "Assistant on this computer" when nothing names it (a name that
  cannot be worked out is traced: `welcome_card`, `no assistant name`). The network is `net.connection()`, the bar's
  own: two local programs, `ip -j addr` and busctl asking the iwd service over D-Bus, never a request out of the
  computer. The bar gives each 15 s, as before; the start screen 1 s (`NET_TIMEOUT`), strict (what cannot be told is
  no line, never "Offline": `ip` failing, or iwd silent while the wifi has an address; the bar says "Offline" then, as
  before), in a thread of its own so that a slow answer drops only that line, and the reason traced (`welcome_card`,
  `partial`). No model.
- **The empty computer** (17 Dec 2026). The owner's first start on his laptop had no agenda entries, no mail account
  and no battery: no card had anything to say, the screen fell back to plain text, and he did not recognise the design
  he had chosen. Now the three cards are always drawn, each with something true and useful: an empty agenda says so
  ("Nothing today or tomorrow": the card reads only those two days) and shows a request that would fill it; no mail
  account says so and shows `/mail account` (the chat's own command,
  help.md), never split over two rows; "Nothing new" is shown with when the copy was last checked (until then a mail
  card without news was hidden), and "Not checked yet" when it never was (no index, or no time in it; an index that
  cannot be read says only "Nothing new"); THIS COMPUTER always has the assistant and the version. At most three lines under each
  label (calm: this is the first thing a beta tester sees); a line too long for its box says it short ("Free today",
  "Bat 64 %", the assistant's name alone, the update without the version, "Update: /update") or is cut with "…"; a
  hint wraps over the free rows. Never cut: the battery (beside a long wifi name the name gives way: "Wi-Fi Re… · Bat
  100 %"), `/update` and `/mail account`. Under 70 columns each card is one row: the longest part that may be cut is
  cut first, then the parts never cut take their short forms, and then the battery is left out (the bar shows it) so
  that an update notice is never lost. Only when every card is late or failed does the screen say "Nothing waiting for you right now." with
  three example requests.
- **Errors**: a card that fails or is late is left out and traced (`welcome_card`, the card, `failed` with the error,
  `late`, or `not started` when no thread could be had; then the screen has no cards and the chat opens as usual); the screen itself is traced (`welcome`: kind, language, cards shown, columns, look); a failure of the whole
  screen is traced and the chat opens with a plain prompt. Never a traceback on screen.
- **A remote provider that cannot be reached**: one plain sentence in the person's language, "No network yet: I am using
  the model on this computer (/ai vps tries it again)." (no default route) or "vps is not answering: ..."; the error
  itself stays in the log (`unreachable`, `remote_wait`). The wait at start ("The network is still starting ... Ctrl+C
  uses the local model now") is unchanged. A provider reached is named by the footer only.
- **The usage notice** ("OSYR is still in development ...") is shown in full once per person: the first start shows it
  (`osyr-firstboot`, per person since the multi-user work); a person who never ran it sees it at their first chat, and
  `~/.local/state/osyr/disclaimer-seen` remembers it. `/help` always shows it, with the last conversation (moved there
  from the start).
- **"Shall I read it to you?"**: read from the same data the cards showed, gathered once (`welcome.Gather.read_text`:
  every entry of today and tomorrow the agenda reader kept, the same count of new mail; no network, no model). The
  first message only is read as an answer (`welcome.read_answer`, compared without accents): a yes word (yesno.py's,
  and ok, vale, claro, d'accord, d'acord, klar, va bene, está bem... in the seven languages) or a "read it" word
  ("léemelo", "lis-le-moi", "lies es vor"...), with nothing after it but more of those or politeness ("por favor",
  "merci", "danke"...), reads it: always written, and said aloud after this explicit yes even with /speak off, a voice
  that fails told as for any answer (`voice.take_failure`). A no ("no", "no gracias", "non merci", "ahora no"...) is
  taken quietly and "What shall we do?" shown. Anything else ("si mañana llueve...", "so what is on tomorrow", "ja
  oder nein") goes to the model as an ordinary first message. Traced `welcome_answer` (yes, no, other) and
  `welcome_read`.
- **Drawing**: text and Unicode box drawing only, measured in terminal cells (accents one, CJK and most emoji two,
  combining marks none, an emoji with VS16 two, a ZWJ sequence one emoji; `cut` never splits them), so borders stay straight with any name or title; the block is at most 120 columns wide. From 70
  columns the cards are boxes side by side; narrower, one plain line each ("TODAY  19:30 Dinner · Tomorrow 9:00
  Dentist"). The chips wrap and become plain lines under 30 columns; the block letters become "O S Y R" under 30.
  The layout is worked out for the width at draw time. If the window is resized while the first, empty prompt waits
  (nothing typed, no message sent, nothing else written at the start), the chat clears the screen and draws the start
  screen again for the new width (`on_resize` in osyr-chat, SIGWINCH): the terminal re-wraps the old long lines on a
  resize and the pieces of the three cards interleave. Not done while typing, while an answer streams or after the
  first message. The cards are not read again (a mail account saved meanwhile shows at the next chat).
- **Colours** (`welcome.Style`): dark and light take the accent as a 24-bit colour (foot) for the labels and the
  letters, the terminal's grey (colour 8) for the borders, dim for secondary text, the terminal's green for the dot;
  high contrast uses no dim and no grey, only bold and the terminal's own colours; classic uses bold and dim of its green
  phosphor; without a colour terminal (`NO_COLOR`, `TERM=dumb`, not a terminal) there is no escape sequence at all.
  Text from outside (agenda titles, the account's name, a provider's name) is cleaned of control and format characters,
  and the screen is written through the chat's own filter that keeps only the style's marks.
- **Seven languages** for every string (`welcome.TEXTS`), from the chat's language (`LANG`). The /help text and the
  usage notice stay in English, as before.
- **Tests**: `tests/welcome_cases.py` (the setting, widths, every screen at 25 to 170 columns in the four looks and
  without colour, each card present and absent from its real source, the empty computer in the seven languages and
  every layout with its exact text in English and Spanish and nothing leaving the process (no socket, no program, no
  model), one name for the assistant on the bar, the footer and the card, the budget, a failing card, the seven languages,
  the bench checks, and the chat in a pseudo-terminal against a pretend provider: notice once, summary, footer, /help,
  yes reads it, greeting, brand, classic banner, dumb terminal, provider unreachable); `tests/theme_cases.py` (the tool
  line); `tests/run.py` (the remote provider named by the footer).
