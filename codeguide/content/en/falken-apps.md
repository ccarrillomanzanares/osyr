---
id: falken-apps
title: The Falken applications
short: Falken apps
summary: Notes, Agenda, Mail, the browser and the rest: how an application declares capabilities, how they become commands and tools, who is asked, views, and undo.
order: 110
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/lib/falken/
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py
  - board/osyr/rootfs-overlay/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/appsdiag.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diag-apps
  - scripts/falken-sync.sh
  - package/drawio/
  - package/falken-browser-ext/
  - board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt
  - board/osyr/rootfs-overlay/usr/bin/osyr-file-pick
  - board/osyr/rootfs-overlay/usr/bin/falken-tabs
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-tabbar
  - package/falken-tabbar/
  - board/osyr/patches/wpebackend-fdo/
commit: 10fe41b3
---

## Why this piece exists {#why}

OSYR comes with fifteen small applications: Notes, Agenda, Contacts, Mail, the browser, Documents, Sheets, Slides,
Diagrams, Photos, Music, Videos, News, Weather and Maps. They are called **Falken applications**. Falken is a separate
open project (an "agent-native application profile"); OSYR carries a copy of it. The copy is in
{{dir:board/osyr/rootfs-overlay/usr/lib/falken/}}, and {{file:board/osyr/rootfs-overlay/usr/lib/falken/VERSION}} records which commit of the Falken repository it came
from.

The problem Falken solves: an application written for a person has buttons and dialogs, and an assistant cannot use
those safely. A Falken application has **no screen and no questions**. It only says what it can do (its
**capabilities**: "add a note", "move an appointment", "send a mail") and how risky each one is. The operating system,
which Falken calls the **host**, does everything around it:

- it decides whether the person must say yes first;
- it checks afterwards that the thing really happened;
- it writes a line in a log;
- it shows results in a window;
- it takes the last change back when asked.

So fifteen applications behave the same way, and none of them can forget to ask. The model gets short, regular
commands, and the safety lives in code it cannot skip.

## The parts {#parts}

| Part | Where | Job |
| --- | --- | --- |
| the helper for writing an application | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/app.py}} | an MCP server in a few lines: declare capabilities with `@app.capability(...)` |
| the host | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py}} | starts applications, asks, checks, logs, undoes, opens views |
| the view window | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/view.py}} | draws a result in a terminal window |
| the OSYR command line for them | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py}} | turns capabilities into `osyr notes add ...` |
| the applications | {{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/}} | one manifest `<name>.json` and one folder each |
| the office's own drawing | `falken/draw.py`, `pdf.py`, `ttf.py`, `picture.py` | charts, slides and PDF made with the standard library only |

Everything in the Falken library uses only Python's standard library, so it fits in the image.

## An application is an MCP server {#mcp}

**MCP** (Model Context Protocol) is a standard way for a program to offer "tools" to an assistant. A Falken
application is an [[glossary#mcp|MCP]] server over its standard input and output: one JSON message per line.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/mcp.py}} is the least of it, written by hand because [[glossary#buildroot|Buildroot]] has no MCP library. It
holds the `Client` the host uses to start an application as a child process and talk to it, with a time limit
(`timeout`, 30 s) for each answer.

An application is installed by a **manifest**, for example {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/notes.json}}:
a `name`, a `description` (it is what the assistant reads to decide *when* to use the application) and a `command`.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#load_manifests}} reads the `.json` files from three places, in order: the
`apps` folder beside the library (on OSYR that is `/usr/lib/falken/apps`), `/usr/lib/falken/apps`, and the person's
`~/.local/share/falken/apps`; the first with a given name wins, so a person's file can never replace a system
application.

### Declaring a capability {#capabilities}

In {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/app.py}} a capability is a Python function with a decorator. The decorator takes:

- `risk`: one of `read`, `create`, `modify`, `delete`, `send`, `spend`, `grant` (give a permission, approve), `stop` (stop, restart, reset) (`RISKS` in `falken/__init__.py`);
- `params` and `required`: the arguments, as a JSON schema;
- `postcondition`: how to check afterwards that it worked;
- `preview`: a function that says what it *would* do, without doing it;
- `undo`, `view`, `confirm`, `listed`, `network`, `secrets` and a few more.

These become the MCP tool's standard hints (`readOnlyHint`, `destructiveHint`; the table `ANNOTATIONS`) and Falken's
own fields in `_meta` (keys such as `falken/risk`, named `META_RISK`... in `falken/__init__.py`). The application
never asks the person anything and never writes the log: the file says so in its header. When the host passes
`falken/dry_run`, the application only answers with its preview.

A look at {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/notes/notes_app.py}} shows the pattern: `list` and `find` are `read`; adding a
note is `create`; changing a part is `modify`; moving a note to the trash is `delete`. Nothing is destroyed: each change
keeps the version before it in `~/Notes/.versions`, and deleting moves the note to `~/Notes/.trash`. The notes
themselves are plain Markdown files in `~/Notes`, which any other program can read; the other applications store their
data the same way, in ordinary formats (an `.ics` calendar, a `.vcf` address book, `.odt`, `.ods`, `.odp`, `.drawio`,
Maildir).

## What the host does for every call {#host}

{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#call}} and the inner `_call` do this, in order:

1. **Start** the application and read its capabilities.
2. **Look at the risk.** Only `read`, `create` and `modify` run unasked (`UNASKED_RISKS`). The user is asked first for
   any other (`delete`, `send`, `spend`, `grant`, `stop`, a capability that declares no risk, `unknown`, or a risk this
   host does not know), and when the capability carries `falken/confirm`. Nothing runs yet. The host
   asks the application for its **preview**, makes a one-use random **token**, stores *only a hash of it*
   (`_key`) in `pending.json` in the state folder, and answers `CONFIRM_REQUIRED` with the token. The token is valid
   for `TOKEN_TTL` (300 s).
3. The call is **repeated with `--confirm TOKEN`**. The token must be the same, unexpired and for the same
   arguments, or the answer is `CONFIRM_INVALID`. The assistant may pass the token only after the person's yes
   (how the chat asks is in [[assistant]]).
4. **Run** it.
5. **Check** it: if the capability has a `postcondition`, the host calls a *read* capability and compares
   (`verify`, `matches`); only a `read` capability may do the check. If the check fails the answer becomes
   `NOT_VERIFIED`. If the check could not even run, the
   action is reported done but "not confirmed", and the hint says *not to repeat it* (a mail that was probably sent
   must never be sent twice).
6. **Log** it, in the person's audit log `~/.local/share/falken/audit.jsonl` (`audit`). Secret arguments are replaced by
   `[secret]`, and the capability's free text (the parameter marked `contentMediaType`) keeps only its first 60
   characters and its length (`redact`, `LOG_TEXT`). A request that waits for a yes, and a token that is refused, are
   logged too.
7. **Show** a view if the answer has one (next section).

Two special cases are worth knowing. A capability marked `risk_by_preview` (the browser's "press a button") has the
risk its preview reports (what the browser reports is in [[falken-apps#browser-asks]]); the
preview is asked first on every call that carries no token, and may raise the risk but never lower it. And every call
that reaches the browser through the host's `call` (also one another application makes inside its own call, as News
does to open a story) adds a byte to a file of the session (`note_browser_reached`). The chat compares its size before
and after a call, so it knows when a result may carry a web page's text.

One more input exists for programs of OSYR, never for the assistant: `request_meta` of `_call` (the `meta` argument of
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#run}}). Another OSYR command in the same process can add keys to the real
call's `_meta`; they travel on the application's standard input, are not written to the audit log, and the application reads them
as `app.meta`. Ring mode uses it so that Mail can add `X-OSYR-Ring` headers to a call invitation ([[calls#ring-mode]]): the
Mail application accepts them only from `_meta`, only in the strict shape, and only for a mail with one recipient.

:::why
The token is stored hashed because `pending.json` is in the person's folder, which a program of the assistant may
manage to read. What is on disk is of no use to repeat a call; the real token travels only to whoever asks the person.
:::

## Views: what the person looks at {#views}

A read capability may answer with a **view**: a document or a list meant for the person's eyes. The application
draws nothing. The host writes a small request file in the session's folder
(`view-<app>.json`: which capability and arguments), opens a window with
{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#open_view}}, and the window ({{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/view.py}}) calls that
capability again every 0.3 seconds (`POLL`), so it always shows the work as it is now. The window is OSYR's terminal,
`foot`, running `falken.view`; it draws with the terminal's own bold, dim, italic and reverse only, and shows pictures
as sixel (a terminal image format) when it can. A view that is up holds a lock (`view_alive`), so no stale process
number can be wrong. The assistant gets only the short `data` of the answer, not the view.

New in v0.72.0: the call's `data` also says where the view's window is. After a view opens, the host
calls {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#view_place}}, which asks OSYR's `desks.where_view`
([[the-box#desktops]]) and adds `desktop`, `screen` and `desktop_shown` ([[glossary#place]]); without sway or without OSYR
it adds nothing.

`osyr <app> hide` closes the window. A window that crashes leaves its traceback in `~/.local/state/falken/views.err`
(`error_file`); past 64 KB (`ERR_MAX`) the file is moved aside to `views.err.old` and a new one is started.

## Undo {#undo}

Each successful answer may carry an `undo`: the call that takes the action back. The host keeps it in the log entry.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#undo}} finds the latest action that went well, has an `undo`, and was not
already undone (`last_undoable`), and runs that call **through the same door as any call**: if the undo is itself a
delete, the person is asked. Asking again takes back the one before. When the call comes from the chat, `OSYR_CHAT_SESSION`
keeps the conversations apart: "undo that" in one chat never undoes another chat's change. From a terminal there is no
session, and undo takes the last change.

## From capabilities to `osyr` commands {#commands}

The assistant and the person use applications as ordinary `osyr` commands: `osyr notes add ...`, `osyr agenda list`.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py}} does this. The commands are **not** in the parser of [[osyr-cli]]; the
dispatcher in `cli.py` sees that the first word is an installed application (`names()`) and calls
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#run}}.

Nothing in `falkencli.py` knows any application. From each capability's schema it builds:

- the **usage line** (`usage`): required arguments in order, optional ones as `--name value`;
- the text the model reads (`command_lines`), with the application's own `instructions`;
- two commands every application gets from the host: `undo` and (if it has a view) `hide`.

A free text (the parameter whose schema has `contentMediaType`) goes last, in quotes, or apart in `--text` for long
text with quotes or lines. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#parse}} reads what a small model writes loosely: a
phrase in quotes is one argument, unquoted words join into one, a number goes where a number is wanted, a list is
accepted as JSON or as one word. When the words can be read in **two** ways it refuses and says how to write them
(`readings`); it never guesses.

Three commands are for the person alone: `osyr mail account` (it asks for a password without echo, and refuses with
`USER_ONLY` when there is no terminal or `--json` is used) and the browser's `history_clear` and `history_pause`
(`PERSON_ONLY`). The assistant must never ask for the mail password in the chat.

`osyr mail account` ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/mail/mail_account.py}}) asks its questions in the person's language, in all seven (`T`); the yes letter is the local one (`s`, `o`, `j`, `y`) and `y` always works. The mail server's own error messages stay in English. In Documents, `documents.new` from a note starts the document with the note's own title line when the note has one (`'# '`), and lists the numbered parts in its answer (`part_numbers`, up to 40 parts), so a later change names the right part. When a rewritten part of a document or a note keeps at most a quarter of the old part's words (`lost_words`), the answer adds one hint saying how to undo it. Sheets' advice for adding up only some rows (no `SUMIF`): a column of `IF(...)` and a `SUM` of it.

Small answers were made plainer: listing mail says ", none unread" when nothing is unread; Sheets' undo names the cells that are errors in the restored sheet (up to 10, then "and N more"); and Agenda reads a bare month ("december", "diciembre de 2026") as the end of a repetition on that month's last day (`month_end`).

Agenda's `find_event` (`agenda_app.py`) acts on an appointment only when **all** the words of the request are in its title; day and time words ("the dinner with Ana on Friday") are not title words, and a day said that way is read as the day. When only some words match, nothing is changed or deleted: the answer is `NOT_FOUND` with the closest appointments in `next`. Mail's `find` stops after the newest `MAX_FIND_SCAN` (3,000) mails of a folder and says so, naming the folders, without suggesting "another date"; the mail list says how many mails of the whole folder are unread when that differs from the ones listed (so ", none unread" can no longer hide an older unread mail).

How these capabilities become the assistant's tools in a chat turn is in [[assistant]]; what the window's yes/no does is
there too. This chapter stops at the host's answer.

## The browser {#browser}

The browser ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/}}) is the most delicate application. The engine is `cog`
(WPE WebKit), started without automation so sites are not told it is driven. Each tab is a window on workspace 2. The
assistant reads and acts through a **web extension** that runs inside each page, package
{{dir:package/falken-browser-ext/}} (C code; `policy.c` is tested apart by `test_policy.c`). The rules in the code:

- The page's process connects to a socket of the session's folder, and the link
  ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py}}) knows each page by the kernel's own word for its process
  (`SO_PEERCRED`), bound to its tab, so a page can speak only for itself.
- The extension **refuses** password, one-time-code and card fields (`falken_sensitive`, `falken_card` in
  `policy.h`): it never returns their values, and filling them is refused. The person types them in the window, or the
  password vault fills them ([[everyday-tools]]) after the person's key, on the exact origin, in the main frame only.
- When the vault finds no password for the page's exact site, `browser.autofill` (`autofill` in `browser_app.py`) answers `NO_ENTRY_FOR_SITE`. If the vault says some entries are saved for other addresses (`near_count`), the hint to the assistant adds only **how many** and that the person can see them with `osyr passwords list` in a terminal; the site names are not given to the assistant.
- Opening an address uses the capability's preview (`falken/address`), so the system can ask about an address the
  person did not type before anything leaves.
- Writing in a field counts as `send` (the page's script reads it at once), unless it is words the person typed in
  this conversation.
- A download goes to `~/Downloads` with rules in `browser_download.py`: http(s) only, a size cap, a new name, never an
  executable file.
- cog is patched (`package/falken-browser-ext/cog/`, applied in order from `external.mk`): `0001` lets the sandboxed
  page process read the link's folder; `0002` and `0003` give the window its title and address and make a page's
  popups views of their own; `0005` writes the small file the tab bar reads and adds the tab keys ([[falken-apps#tabbar]]); `0006` adds Ctrl+T, the address prompt for a new tab; `0007` marks a tab that holds a certificate yes, so it is not put to sleep; `0008` to `0010` are the basics ([[falken-apps#basics]]); `0004` adds `--client-certificate-helper`. When a site asks for a TLS client
  certificate, WebKit emits `authenticate` in cog's own process (the page's process is not involved); the patch,
  through an emission hook that covers every view and popup, asks the helper the browser gives it (the password
  vault's, [[everyday-tools]]), one request at a time, and hands WebKit the certificate it answers, or none (the
  handshake goes on without one). A yes is kept for that host and port while the vault stays unlocked; a no or anything
  else ten minutes; at most five windows per tab, whatever the host or port. Unpatched cog cancels such a load.

`osyr-web-prompt` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt}}) is the Super+O key: a small menu where the person types an address
or words, then runs `osyr browser open`, the same entry point as the assistant (which browser it opens: [[falken-apps#routing]]).
When it was started from a window of the Falken browser, it sets `OSYR_BROWSER_KEEP=cog`, and the tab bar does the
same ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-tabbar}}): what is typed there stays there. With its one option, `--new-tab`
(Super+T, Ctrl+T in a browser window, the tab bar's "+"), the menu comes empty, ignoring any window, and what is
typed opens in a new tab (`osyr browser open --new-tab`).

### One call, one time limit {#call-time}

The host gives an application 30 seconds to answer a request, and one browser call may have to wait several times: for the link, a window, a page, its reader. So the waits that only look are cut 25 seconds after the call began (`CALL_WAIT`). Before something that changes a page or the browser, `room` in {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#room}} checks that its whole wait still ends before 28 seconds (`HARD_WAIT`). If it does not, nothing is done, and the answer is the one that action already gives when it fails with no effect, such as `PAGE_NOT_ANSWERING` or `BROWSER_NOT_OPEN`.

`PAGE_NOT_READY` means something else: the action was done and its page is still coming, so the next step is `browser.read`. `open`, `follow`, back, forward and reload also answer it when the Falken browser's page reader has not answered in time, unless the engine has ended (`BROWSER_NOT_OPEN`). And when lack of time cut the wait for a page, a page that did not change is never given as the new one.

### Which browser an open goes to {#routing}

*New in v0.76.0.* Once Firefox is installed it is "the browser" ([[the-box#other-browser-main]]), and
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#open_}} routes each open. Without Firefox,
with `OSYR_BROWSER_KEEP=cog`, or when Firefox cannot be used, the Falken browser does it as before.

| Who opens, and what | Where it goes |
| --- | --- |
| anyone, no address or only the name of the other browser | Firefox is shown, started if needed ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_firefox}}) |
| the person (Super+O, a terminal's link, `osyr browser open`, a view's button), an address | the launcher's `--open` ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#person_open}}), in both states of the setting below |
| the assistant, an address, the setting on | Firefox, through the tools; started with no address first if closed ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_started}}), and a restored tab is never written over |
| the assistant, an address, the setting off | the Falken browser: Firefox takes no address from the assistant |

A command counts as the assistant's when the chat's environment variables are set, unless it comes from a view's button.
If the person's open reaches a running Firefox that cannot be given the address, the result says so
(`delivered: false`).

**Staying where the person is.** When the person spoke or typed from another window ([[voice-anywhere#away]]), the chat
sets `FALKEN_STAY=1` in the application's environment. `quiet()` in
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#quiet}} then makes `open`, `tabs` and
`follow --new-tab` place a new or switched tab on workspace 2 without moving the person (`switch=False`), and the
result says so (`STAY_HINT`). A call with `screen` true (the person asked to see it) moves them as before. For Firefox
OSYR cannot know whether Firefox moved the screen itself, and the hint says not to claim the person stayed. A Firefox
tab switch that Firefox did not make fails with `FIREFOX_NO_SWITCH` instead of saying done.

**Where the browser's window is** (v0.72.0). `browser open` and `browser tabs` add the place of
the window on show to their result's data: `desktop`, `screen` and `desktop_shown`, read from sway by
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#desktop_fields}} (through `desks.where_pid`,
[[the-box#desktops]]; of several windows of one process, the one looked at last). A new cog tab is put on desktop 2 by
sway's rule, so after an open or a switch the window is read again for up to `PLACE_SETTLE` (1 s) until it is there, and
the place said is the one it stays on. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#with_place}}
does it for the tabs' results. With no sway, no window yet, or a tab behind the one on show, the fields are left out. The
reason is a real conversation of 22 Dec 2026 that asked "where is the browser?" six times and got no word of desktops.

**Where the person is.** The window has no bar of its own: cog's Wayland platform keeps the title "Cog" for good, so a
second patch to cog ({{file:package/falken-browser-ext/cog/0002-window-title-and-address.patch}}, applied from
`external.mk` like the first) sets the title of each `falken-browser.*` window from the view itself:
`[<site>] <page title>`. The site is the host of the address the view has committed, always first and in brackets
(a long one cut from the left, so its end stays), with "(not secure)" inside them for plain http; the page's title is
normalised and reduced to letters, digits and plain punctuation (no brackets), then cut to 60 characters, so a page
cannot imitate the site. The engine's `get_uri()` is the address asked for from the start of a load, so the patch
keeps the address at each `WEBKIT_LOAD_COMMITTED` and takes an address change without a load only within the same
origin (`osyr_address_after`); the title follows the page's title, the address and each step of a load. A view
with no web address says "[no site]". The browser's own tab bar ([[falken-apps#tabbar]]) shows this title for every tab, and
sway draws the title bar; only a page in DOM fullscreen hides them. Back, forward and reload are cog's own keys (Alt+Left, Alt+Right, F5). The patch adds Ctrl+L, which starts
`osyr-web-prompt` with the window's id and that committed address in its environment: the prompt's label is the site
("(not secure)" after http), the whole address is the menu's first item on its standard input (never on a command
line), and what is typed opens in that window's tab. The title code is compiled apart by
`tests/browser_cases.py` (`tests/data/cog_title_test.c`).

**Windows a page opens.** cog loaded every new window a page asked for in the page's own view, which breaks sign-in
popups: Google's last page posts its answer to `window.opener`, and there was none. A third patch
({{file:package/falken-browser-ext/cog/0003-page-opened-windows-as-related-views.patch}}) answers WebKit's `create`
signal in cog's Wayland platform: a window opened by a page's script becomes a view of its own, made with
`related-view` (the opener's session, settings, content filters and policies), shown on top in the same window,
because a popup must live in its opener's process and each tab is one cog with one window. Each view has its own
exportable; the frames of a view not on show go back at once, and an exportable is freed only when WebKit and the
compositor are both done with it. `window.close()`, Ctrl+W or closing the window shows the opener again. No window
opens without the person's click or key, at most 3 per tab, a popup denies every permission, and a `target=_blank`
link still loads in place (a `target=_blank` form opens a popup, so its POST arrives). A new view stays hidden until
it is ready to show; one not ready in 5 seconds is closed. Views are told when they are hidden, so `document.visibilityState` is true and
the reader's `hello` says `shown`: `browser_app.pages()` puts the page the engine shows first, and the assistant
acts on the popup while it is up. The title, the keys, back, forward and reload follow the view on show; an address
opened through cog's remote control closes the popups first. A view coming on show gets a plain buffer until it
paints; a tab whose own page closes itself closes its popups and ends. `tests/browser_cases.py` reads the patch; the `browser-popup` vm check runs a popup
that talks to its opener.

### Selecting, the clipboard, sending files {#basics}

Three patches make cog do what any browser does.
`0008` ({{file:package/falken-browser-ext/cog/0008-pointer-buttons-and-modifiers.patch}}) puts the buttons held and the
keyboard's modifiers in every pointer event (upstream compared the button with the wrong numbers, so a drag never
selected text) and takes the pointer's place from its enter event. `0009`
({{file:package/falken-browser-ext/cog/0009-desktop-clipboard.patch}}) joins the page to the desktop's clipboard
(Wayland's `wl_data_device`): WebKit's own clipboard is a table inside cog's process, kept empty. On the person's
Ctrl+V cog reads the desktop's clipboard and sends it to the web extension as a user message; the extension
(`on_user_message` in `extension.c`) gives the focused element a `paste` event with the text, or a PNG picture as a
file. A page may **write** to the clipboard only as the result of the person's own click, Enter, Space or copy key in the
tab on show, and only the first write that reaches cog within 10 seconds of that gesture goes out (before 21 December
2026 cog waited one second, and a busy page's "copy" button said "copied" while nothing went out). The copy is text
only, at most 100,000 characters, and shows a desktop notice "Copied from <site>" with nothing of the content. The
assistant's `browser press` never counts as the person's gesture. A page's script alone never reads it. WPE WebKit runs Ctrl+C and Ctrl+A only in fields, so after those keys
the extension says whether cog should run the engine's own Copy or Select All. `0010`
({{file:package/falken-browser-ext/cog/0010-file-chooser.patch}}) answers a page's file button with `osyr-file-pick`
({{file:board/osyr/rootfs-overlay/usr/bin/osyr-file-pick}}), a menu in the person's look. It lists the home and the
USB disks, never hidden names or the places `zones.hidden()` names, and shows each file's full path before it goes.
It prints the chosen paths, and cog gives the page only regular files. The engine's log says what happened in fixed
words, never content or names. The extension's isolated world is in every frame, so a paste goes to the frame that
has the focus, whatever its site; a held key pastes once. A box ticked, a choice made or a file given marks the tab
"typed", so it is not put to sleep ([[falken-apps#tabbar]]).

### What the browser asks about {#browser-asks}

The browser decides the risk of a press or a link from what the page's element says about itself
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#press_risk}}).

- **The element's own words only**: its text, `aria-label`, `aria-labelledby`, `title` and the `alt` of a picture in it
  (`own` in `reader.js`), never the page's title. `words_risk` reads them against word lists in OSYR's seven languages
  (`PAY_WORDS`, `DELETE_WORDS`, `STOP_WORDS`, `GRANT_WORDS`, `SEND_WORDS`), ignoring case, accents, invisible
  characters and look-alike letters. `judged_words` adds the words that decided to the question when they are not the
  ones on show.
- **Buttons and links differ.** On a button a word counts wherever it is. A link is mostly navigation, so there it
  counts only as the label's action (its start, or the start of a part of it; in German also its end). Some whole labels
  are plain, such as "continue reading" or a cookie banner's "accept all" (`PLAIN_LABELS`, `LINK_PLAIN`).
- **Forms.** A card field or a payment address is `spend`. Any other form that sends is `send`, except a `get` to the
  same site with no sensitive field, which is judged by its button's words. A button with no such word is `modify`.
- **Links by their address too.** `path_risk` looks for words such as delete, logout, confirm or subscribe in the path,
  in a route after `#` and in values such as `action=` (`PATH_WORDS`). `follow` then asks, showing the address.
- **In Firefox more is asked**, because the person's accounts are signed in there
  ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#on_firefox}}): every press, every tick or
  choice in a form, and every switch or close of a tab
  ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#preview_tabs}}).
- **Tab numbers** are those of the list the assistant was last shown: if the tabs changed, `switch` and `close` answer
  `TABS_CHANGED` and nothing is done.

The word lists are words, not understanding: a button named otherwise is a plain button. What the chat asks about web
addresses after a page was read in Firefox is in [[assistant#after-firefox]].

## The other browser, Firefox {#firefox}

The assistant can also work in the Other browser (Mozilla's Firefox, [[the-box#other-browser]]), but only when the person turns it on. The setting is `browser.engine.firefox`, off by default, kept in `~/.local/share/falken/browser/engine.conf` (a folder the box and the file tools never see). {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#firefox_on}} counts it as on only when that file is a plain file of the person's own that nobody else can write, no longer than 4,096 bytes, and the last line about the setting says `on`. The person changes it with `osyr browser engine firefox on` or `off`; plain `osyr browser engine` shows the state. This command is theirs alone: `falkencli.py` answers `USER_ONLY` when it comes with `--json` or without a terminal, and `osyr-chat` refuses any extra word after `browser engine` ([[assistant]]), because a page could talk the assistant into widening its own reach. With the setting off the assistant's tools do not touch Firefox and work as before; the one thing left is that an address the person opens reaches a running Firefox ([[falken-apps#person-open]]).

- **The extension** is in {{dir:package/falken-browser-ext/firefox/src/}}: id `falken-browser@osyr.org`, no private windows, one background script that keeps a native port open and one port per page. In each page of an http(s) address (main frame only) run `policy.js` (a port of `policy.c`, so the same password, code and card fields are refused), `reader.js` (the very file cog's extension uses) and `content.js`. `rules.js` holds the checks as plain functions so that the tests can run them. `firefox/pack.py` packs them into one file, `/usr/share/osyr/firefox/falken-browser.xpi`, which the other browser's policy installs ([[the-box#other-browser]]). A page that Firefox keeps for "back" lets go of its port (`pagehide`) and links again when it is shown (`pageshow`), so a tab never holds a second, silent document. The background's `create` brings the new tab to the front and answers whether Firefox says it is in front; if it is not, `browser open` says so (`FX_BEHIND`). The open reads the new tab by its id; the next read says it shows the tab on show (`FX_READ_NOT_NEW`), and numbered items stay bound to the document last read (`NO_SUCH_ITEM`, "read again"). Because that welcome window is off, a new tab normally comes to the front; the "stays behind" hints are the fallback for any other window of the browser's own.
- **The native host**, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}}, is started by Firefox itself through the manifest {{file:board/osyr/rootfs-overlay/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json}}, which allows only that extension. It listens on nothing: it connects out to the link and relays one JSON message each way. Whatever the extension sends is treated as untrusted: only a known shape, an answer to a request still waiting, or a list of documents is passed on, and addresses must be http(s).
- **The link** gets a third socket, `engine.sock`, in the same private folder as the others. `host_peer` accepts a process only if it has the person's user id, is the system Python running exactly the host file with the manifest and the extension id as its arguments, and its parent is the person's Firefox: a program in `/home/.osyr/firefox` that only the installer's account owns, started with exactly the arguments the launcher gives. Mozilla's `firefox` file is a small stub that turns into `firefox-bin` in the same process, so `firefox_launched_as` accepts the program as itself, or the stub next to its `firefox-bin`. A page of Firefox is known as `fx.<tab>.<document>`, its tab as `f<number>`, and the link masks what a vault filled in the same way as for cog. While the setting is off the same host is accepted only to open addresses ([[falken-apps#person-open]]).
- **Which browser.** The link follows sway's window events (`Link.focus_event`) to know which browser window the person looked at last. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#in_use}} chooses the browser once per tool call: Firefox when it was looked at last, cog when cog was and has a tab, otherwise the one that has a tab: cog first, or Firefox first once it is "the browser" (v0.76.0). A call marked `OSYR_BROWSER_KEEP=cog` always gets cog. The governing rule is in {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_view}}: only two things mean cog, the setting off, or no host connected while Firefox was not the one looked at last. Everything else (a slow, busy or unreadable answer, or Firefox looked at last with no host) fails with a code such as `PAGE_NOT_ANSWERING`, and the tool **never turns to cog** instead. Firefox in front with no page of a normal window gives `OTHER_BROWSER_NO_PAGE`. The first tool call starts the link and waits for it up to 30 seconds (`LINK_WAIT`), cut to what that call has left ([[falken-apps#call-time]]), but stops waiting as soon as it answers; a link that is still starting when the time ends gives `PAGE_NOT_ANSWERING`, not "the link did not start".
- **Names.** `browser open` with only a browser's name is not a web search: `browser_name_only` answers `OTHER_BROWSER` for Firefox and `NOT_ON_OSYR` for Chrome, Edge or Safari, and the hint says to open it with `app run Other browser`. More words ("firefox download") are still a search. Once Firefox is "the browser" (v0.76.0), its name alone shows Firefox instead ([[falken-apps#routing]]).
- **The setting is the person's.** `osyr browser engine firefox on|off` is refused for a program (no terminal). In the chat the assistant may ask for it, and the person answers a question whose words OSYR fixes ([[assistant#tools]]); only their yes writes the setting.
- **The link says what it did; the host logs only that.** New in v0.72.0. A link that takes a host
  sends it the line `{"linked": true}` (`HOST_LINKED`), and one that refuses it, `{"refused": WHY}` with a fixed word
  (`refuse_word`; `second_browser`, the only refusal a person's own Firefox meets now). The host
  ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host#link_word}}, `Host.read_link`) logs
  `linked` when it hears `{"linked": true}` or the link's first request, `refused` with the reason (such as
  `link_second_browser`; once, until a link takes the host again) when it hears a refusal, and a link that closes at
  once with no word (the link restarting, a program that is not the link) as one `dropped` with `link_closed`, never as a
  refusal. Before, the host logged `linked` and `unlinked` every two seconds when the setting was off, and then one
  `unlinked` with `refused`.
- **The vault fills there too**, with the setting on, by the person's key in the vault's window, only into the active tab of the normal Firefox window looked at last, its top document, and only an entry of exactly that tab's origin ([[everyday-tools#passwords]]). The password goes vault, link, host, background, page script and field in memory only; the link's `fill` path and the host pass refusals as codes and mask every answer. The origin is checked three times with fresh facts: by the vault, by the extension's background (`tabs.get`: active, not private, in the last focused normal window) and by the page's script. A private window is never listed, read or filled: with one in front the vault refuses. When the vault's own window is in front (Super+P), the fill is for the window focused just before it, and a refusal now carries a short word that tells which check refused, in `passwords.log` only (v0.72.0; see [[everyday-tools#passwords]]). After a fill, the same rules as on cog hold (the same reader, the same masking, the same send question). New in v0.72.0: the window the fill follows is looked for only on the vault window's own workspace, and only if that window is really the vault's; and a link that is not OSYR's own gives the refusal `LINK_NOT_OURS`, never "the browser is not open" (details in [[everyday-tools#passwords]]).
- **For the `front` tool only**, `browser tabs` adds `engine`, `firefox` and `looked_pid` when the chat sets `FALKEN_FRONT=1`, and the chat strips them before anything reaches the model ([[voice-anywhere#front-tool]]).

### An address the person opens: "person-open" {#person-open}

*New in v0.76.0.* With the setting off, the link used to refuse Firefox's host. Now it accepts it **open-only**
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#OpenOnlyHost}}), so that an address the
person opens can become a new tab in the Firefox that already runs. The open-only host is kept apart (`Link.opener`,
never `Link.host`): every other request answers as if there were no host, it can only be asked to create a tab, and of
what it sends only the answer to that request is read, kept as ok or one of a fixed list of codes (`OPEN_CODES`).
Other lines, such as the extension's lists of pages with their addresses, are dropped without being parsed. It does not
keep the link running. When the setting changes, the host is dropped and connects again in the other mode.

The request (`{"op": "firefox", "tabs": "person-open", "url": ...}` on `control.sock`) is served, in both states of the
setting, only to the other browser's launcher
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#launcher_peer}}): same user, the system
Python, the launcher's exact command line with that very address, and no chat session in its environment. Anyone else
gets `NOT_THE_LAUNCHER`. Then come a limit of `OPENS_MAX` (8) opens in `OPENS_WINDOW` (10) seconds (`TOO_MANY`), the
link's own address rule (`BAD_ADDRESS`), and `HOST_GONE` when no host is connected (the launcher asks again, which is
not counted twice). A program of the same user could imitate the launcher or simply run it: what it gets is an address
opened, as when Firefox is closed, and nothing of Firefox.

## The browser's own tab bar {#tabbar}

Sway's tabbed layout could only show window titles, and it could not tell a sign-in popup from a page. So the browser has
a tab bar of its own. The design and the reasons are in `docs/BROWSER-PLAN.md`, section 14. It has four parts.

**The windows.** Workspace 2 shows one browser window, the tab on show. The other tabs wait in sway's *scratchpad* (a
hidden shelf for floating windows). `show_command` in
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_command}} builds the one sway command that puts a tab on show
and hides the one before; the bar builds the same command from the same tree, and a test compares them. Sway has no
rule for `falken-browser.*` windows any more, because any program can give its window that application id. A window
counts as tab `t<N>` only when the process id that sway takes from the Wayland socket is the one of the engine the
application started for that tab, and the application itself moves its engine's window to workspace 2.

**The bar** ({{dir:package/falken-tabbar/}}, C, built by {{file:package/falken-tabbar/falken-tabbar.mk}}) is a Wayland *layer-shell* surface: a strip
the compositor reserves at the top of the screen, on the bottom layer so the vault's window stays above it, with no
keyboard focus. It is drawn with cairo and pango on the output of workspace 2, only while that workspace shows a
browser tab. Row 1 has one tab per window, in the order they were opened: a coloured tile with the first letter of the
site (or its icon), the site in bold and the page's title in italics. Words such as "Popup", "not secure" and
"not loaded" are drawn by the bar on coloured labels; a page cannot draw them. Row 2 is optional and shows the address of the
page on show. A left click shows a tab, the middle button closes it and the right button pins it (held for 600 ms,
it puts the tab to sleep). After the tabs
the bar draws a "+" button (two lines, not a letter) in room the layout keeps for it, so no tab can cover or move
it; a left click starts `osyr-web-prompt --new-tab`. `sway.c` reads
sway's tree, `strip.c` orders the tabs, `text.c` cuts and cleans every text. Its words come from two places: the window
title (patch `0002`) and a small file the patched cog writes for the tab on show, `$XDG_RUNTIME_DIR/falken/browser-bar/t<N>`
(patch `0005`: the engine's pid, whether the view is a page or a popup, and the address it has committed). The bar
reads both as a stranger's bytes: printable ASCII only, size limits, a query cut to `?…`, and letters that look like a
bracket or a bar removed (one list, `lookalike.h`, shared with the title code). It never opens or runs what it reads.
`/usr/lib/osyr/osyr-tabbar` starts it from the sway config in the person's look and keeps it running; its errors go to
`browser-bar.err` in Falken's state folder. The problem report counts its lines (`ERR_FILES` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/appsdiag.py}}) and copies the ones that have the exact shape of the bar's own fixed messages
(`bar_steps`: a time, a fixed sentence, tab and exit numbers; no call of the bar logs an address or a title); other lines in the
file, such as a traceback of a program the bar started, are only counted.

**The keys.** `falken-tabbar --send WORD` (`left`, `right`, `next`, `prev`, `address`, `pin`, `1` to `9`) works with or without
the bar running. The sway config ([[desktop]]) binds Super+Left and Super+Right to it (with plain focus as the
fallback), Super+Shift+O shows or hides row 2 and Super+Shift+P pins the tab on show. Inside the browser window,
patch `0005` adds Ctrl+Tab, Ctrl+Shift+Tab, Ctrl+PgUp, Ctrl+PgDn and Alt+1 to Alt+9 (the ninth is the last tab).
Super+T, and Ctrl+T inside the window (patch `0006`, which takes the window's id and address out of the prompt's
environment), open the empty prompt for a new tab.

**Pinned tabs, tabs not loaded, restore.** The person's tabs are kept in `strip.json` in the browser's data folder
(`~/.local/share/falken/browser/`, hidden from the box and from the pages). {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_strip.py}} reads and writes it
as a stranger's file (size cap, a file of the wrong shape is set aside as `strip.json.damaged-N`, each slot checked on
its own). The pinned tabs come first and keep the address they had when pinned. At the start of a session every slot
comes back **not loaded**: the pinned ones, then at most `RESTORE_MAX` (30) others. A not-loaded tab has no process
and uses no memory until the person clicks it or goes to it with the keys. The program for this is
{{file:board/osyr/rootfs-overlay/usr/bin/falken-tabs}} (`list`, `pin`, `unpin`, `load`, `drop`, `sync`); it is the **person's alone**.
It refuses to run with the assistant's marks (`USER_ONLY`), and the shell guard refuses any line that names
`falken-tabs`, `falken-tabbar`, `browser_strip` or `browser_icon` ([[guards]]). The assistant's tab list, tools and
answers are unchanged: it sees only the open tabs, and "the second tab" counts them in the order they were opened.
The strip keeps a query (a restored page needs it) but never a fragment, keeps only the pinned tabs while the history
is paused, and `history_clear` forgets the others.

**Sleeping tabs.** A tab costs 160 to 600 MB, and the laptop also runs the model. Every 5 seconds the bar reads the
kernel's own memory figures, `/proc/meminfo` and the pressure file `/proc/pressure/memory` (no root needed).
{{file:package/falken-tabbar/src/mem.c}} decides whether memory is **short**: much waiting for memory, little memory
available with little swap free, or swap nearly full with little memory. It stays short until all the "enough"
figures hold again, so the state does not flip at one edge. While it is short, the bar runs `falken-tabs sleep
--auto`, at most once every 30 seconds and never just after a tab switch. Under the application's lock, `falken-tabs`
picks the open tab that has gone longest without being on show. It knows when each tab was last on show from a file
the bar writes, `browser-bar/shown`. It ends that tab's engine by the pid the application recorded and checked, never
by name. The slot stays in the bar, marked "asleep", and selecting it loads it again. Some tabs are never chosen:

- the tab on show, and one on show in the last 5 minutes;
- the assistant's current tab;
- a tab whose cog says `keep` in its file (patch `0005`): sound playing, work not sent since its last load (a
  key typed, or a box ticked, a choice or a file given, which the web extension or patch `0010` tells cog), a sign-in window open, or a certificate yes kept (patch `0007`).

A sleeping tab loses what lived only in its process: session cookies, `sessionStorage`, the scroll position and a
page reached by a form. The help says so. The person can put a tab to sleep by hand (the right button held), but not one with work not sent or a sign-in
window open (a notice says why), and
`falken-tabs sleep off|on|status` turns the whole thing off or on. Because the assistant's list is the running
engines, a sleeping tab is not a tab for it, and its next numbered action after such a change is refused with "The
page changed". Each sleep is one line in `browser-bar.err`, with numbers and fixed words only.

**Site icons.** {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_icon.py}} fetches `https://<site>/favicon.ico` for a site a tab
committed, never the bar. A worker started by `falken-tabs sync` fetches with no cookie, to public addresses only (the
name is resolved once and that address is used), with a size, time and redirect limit, and nothing at all while a
proxy is set or the history is paused. The picture is decoded in `bubblewrap` with no network (ICO, PNG, GIF, JPEG or
WebP only) into exactly 4096 bytes of 32x32 pixels, and cached in the data folder (at most 500, fetched again after a
week). The bar draws only a file of exactly that size, and only when the origin it draws is the tab's.

**Private folders.** The browser's own folders are made and checked by `private_dir`, one in `browser_app.py` and one in
`browser_icon.py`: a folder that is a link is refused, and it is open to its owner only (mode 0700). Since v0.75.0
every missing folder on the way is made with that mode too
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#makedirs_private}}). Python's `os.makedirs` gives the mode only
to the last folder, so the first time the browser made `~/.local/share/falken`, that folder was open to other accounts
until the next start.

**A fix in the display.** {{dir:board/osyr/patches/wpebackend-fdo/}} holds a patch to WPEBackend-fdo, the library that gives the engine's
web process its display, applied from `external.mk`. Without it, a web process used again after a cross-site
navigation was cut from the display and the tab showed no new page.

**When memory runs out.** Web pages are ended first ([[login-and-session#memory]]). `browser_app.start_engine` starts
each tab's engine at 800, a value WebKit's processes inherit, and, when the person's user manager runs, in a scope of
its own (`systemd-run --user --scope` in `osyr-web.slice`, `OOMPolicy=kill`), so systemd-oomd or the kernel ends a
whole tab, never half of one. `--expand-environment=no` keeps systemd-run from replacing `${NAME}` in the page's
address with the person's environment. A small shell writes one byte on a pipe once the scope is made, so an engine
that ends at once is not taken for a refusal; a real refusal starts the tab again without a scope. The tab's
processes are read from its scope's `cgroup.procs`, and the ones that cannot be moved because they are not the
person's (non-dumpable) are counted in the bar's log. The bar also runs `falken-tabs sync` when the tab on show changes, and
`order_for_memory` moves the tabs not on show to 900. A tab ended this way is a crash to the strip: it stays, not
loaded. When memory was short (`memory_short`: the kernel's count of OOM kills went up, or memory pressure is high),
the person sees one notice, "A page was closed to free memory", and the bar's log gets a line. The diagrams
editor's engine starts at 800 too.

The tests: `tests/browser_strip_cases.py`, `tests/browser_icon_cases.py`, `tests/memorder_cases.py`, `tests/tabbar_headless.py` (the image's sway,
headless, with the bar), the C tests in {{dir:package/falken-tabbar/src/}} and the `[browser-bar]` and `[browser-tabs]`
checks of the `vm` suite ([[tests-and-bench]]).

## News: being called on time {#news}

News ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/}}) has work to do without anyone asking: it prepares the daily briefing at the time the person chose and checks the alerts. OSYR calls its `tick()`
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/news_app.py#tick}}), which returns the notices to show and never speaks. Until v0.72.0 that call happened every minute. Now the timer is armed for the time News says it is next needed:
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/news_app.py#next_due}} follows the same rules as `tick` and gives that time, or `None` when News has nothing to do (no sources, or neither alerts nor a daily briefing chosen).

- **Alerts:** `ALERT_EVERY` (45 minutes) after the last check.
- **Daily briefing:** at its time today, never before the day it starts from. After a failed try the next one is `READY_RETRY` (600 s) later; once the briefing is ready for the day, or `READY_TRIES` (3) tries are spent, the next time is the next day's.
- The answer is never in the past.

The timer is armed by `next_wake` in `remind.py` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py#next_wake}}, see [[everyday-tools#timed]]): the first of the next Agenda reminder and News's time, never later than `AGENDA_CAP` (12 hours) from now and never before the next minute. A News without `next_due` falls back to every minute.

## The editor for diagrams {#drawio}

Diagrams keeps each diagram as a `.drawio` file. For "open it so I can edit it" OSYR ships the draw.io editor,
offline: {{dir:package/drawio/}}. {{file:package/drawio/drawio.mk}} downloads the release's web files (hash-checked) and
**deletes** what must not be there: servlets, remote services (OneDrive, plugins, PlantUML, export pages), templates and
all languages but OSYR's seven. `PreConfig.js` and `PostConfig.js` switch off every remote service. The editor is served
on 127.0.0.1 by the Diagrams application's helper, with a Content-Security-Policy that lets it load nothing else.

A diagram written as plain boxes, with no kind said, becomes an infrastructure diagram when its boxes are named like one: `plain_infrastructure()` in `diagrams_app.py` asks for at least three different infrastructure types, one of them a word that is nothing else (a firewall, a load balancer, or a box called DMZ). Router, switch or cloud alone do not count, because "Saw -> Router -> Sander" is a flowchart. The type words (`diagrams_kinds.py`) are known in the seven languages, in the singular and the plural.

Reading or finding a PDF that holds a form (`pdf_is_form` in `documents_app.py`, which uses the same look as `osyr files`, with one 20-second budget for all the looks of a request) adds a hint: it is a form with boxes to fill in, so do not write a new document for it; `osyr pdf form fields` and `osyr pdf form fill` are the way. Before, a model followed the hint for copying a document, wrote a new `.odt` and said the form was filled.

## Keeping the copy up to date {#sync}

Falken is developed in its own repository. {{file:scripts/falken-sync.sh}} copies the library, the host and the fifteen
applications OSYR ships into `usr/lib/falken`, refuses a checkout with uncommitted changes, and writes `VERSION`
(commit and date). The script says to commit both together. So the tests, the benchmark and the file-by-file update
all use this tree as it is, not a download.

## How it is checked when something goes wrong {#diag}

When a person sends a problem report ([[diagnostics]]), {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/appsdiag.py}} says how the
applications work **without ever saying what they hold**. It has two halves:

- `record` writes a line in `~/.local/state/osyr/apps.log` for each call the assistant makes: time, application,
  capability, result code, seconds, and, if the application crashed, the file names, lines and kind of error. Never the
  arguments, the text or the error message, which can hold a title or a file name.
- `collect` (run through {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diag-apps}}) writes the `apps/` section of the report: for each
  installed application, whether it starts and how many capabilities it has; counts (notes, events, songs, photos...);
  and a few yes/no checks (a mail account configured, LibreOffice present). Never a name, a title, an address or a mail.
  The host's own log has the person's words, so only its fixed fields are read.

## What this does not do {#limits}

- The host's confirmation protects against the *assistant* acting by itself. A person's own command in a terminal
  goes through the same host and gets the same `CONFIRM_REQUIRED` answer, but `falkencli.py` asks no yes/no question
  there: the plain-text answer shows what would happen, and the token is only in the `confirm` field of the `--json`
  answer.
- The assistant reads and drives the other browser only with the person's setting on; with it off, the one thing that reaches Firefox is an address the person opens. The password vault fills there only with the setting on.
- An application is trusted code of the image. The host does not sandbox it; the rule is that it does what it declares.
- Risk is declared by each application; the host believes it (except for `risk_by_preview`, where the preview decides).
