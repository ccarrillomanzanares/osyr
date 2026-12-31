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
  - package/osyr-browser-ext/
  - board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt
commit: 5207964c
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

The browser application ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/}}) is the most delicate one, because it
works in the person's own browser, OSYR Browser, with the accounts they are signed in to. OSYR Browser is OSYR's build of
Firefox's code; how it is installed, started, placed and closed is in [[the-box#other-browser]]. Nothing starts it with
automation, so no site is told it is driven. These are the pieces between the assistant and a page:

| Piece | Where | Job |
| --- | --- | --- |
| the application | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py}} | the capabilities (`open`, `read`, `follow`, `fill`, `press`, `tabs`...), what each would do, how risky it is |
| the link | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py}} | a small background program between the application and the browser; it keeps the person's permissions and checks each request ([[falken-apps#firefox]]) |
| the native host | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}} | started by the browser itself; passes messages between the extension and the link |
| the extension | {{dir:package/falken-browser-ext/}} | reads and acts inside a page, only in a tab the link says |

The rules in the code:

- **Nothing is read or done in a page without the person's yes**, given for one request only ([[falken-apps#grants]]).
  Opening an address needs no such yes, but reading what came does.
- The extension **refuses** password, one-time-code and card fields: it never returns their values, and filling them is
  refused (`SENSITIVE_FIELD`). `policy.js` decides which fields these are. It is a port of `policy.c`, which stays as the
  reference: the tests run both on the same inputs. The person types such a field in the window, or the password vault
  fills it ([[everyday-tools#passwords]]) after the person's key, on the exact origin, in the main frame only.
- When the vault finds no password for the page's exact site, `browser.autofill` (`autofill` in `browser_app.py`) answers `NO_ENTRY_FOR_SITE`. If the vault says some entries are saved for other addresses (`near_count`), the hint to the assistant adds only **how many** and that the person can see them with `osyr passwords list` in a terminal; the site names are not given to the assistant.
- Opening an address uses the capability's preview (`falken/address`), so the system can ask about an address the
  person did not type before anything leaves.
- Writing in a field counts as `send` (the page's script reads it at once), unless it is words the person typed in
  this conversation.
- A download goes to `~/Downloads` with rules in `browser_download.py`: http(s) only, a size cap, a new name, never an
  executable file.
- The application's own folders are made and checked by `private_dir`: a folder that is a link is refused, and it is open
  to its owner only (mode 0700). Every missing folder on the way is made with that mode too
  ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#makedirs_private}}), because Python's
  `os.makedirs` gives the mode only to the last one.

`osyr-web-prompt` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt}}) is the Super+O key: a small menu where the person types an address
or words, then runs `osyr browser open`, the same command as the assistant's. With its one option, `--new-tab` (Super+T), it
adds `--new-tab` to that command. For the person both keys end the same way: a running browser gets the address in a new
tab ([[falken-apps#person-open]]).

### Reading and acting in a page {#basics}

`browser read` gives the page's text, cut at 2,200 characters (`READ_MAX`; three times that with `more`), and up to 30
numbered links, buttons and fields (`ITEMS_MAX`). `follow`, `fill` and `press` take those numbers. The number belongs to
one document of one tab: if the person changed tab, or the page is another one, the answer is `NO_SUCH_ITEM` ("read
again") and nothing is touched.

- **`press`** looks first. Its preview says what the button would do, with every field a form would send, and gets a
  *ticket* from the page. The real press carries that ticket, and the page's reader does it only if the element is still
  what the preview showed. A form with more than 30 fields (`FIELDS_SHOWN`) is refused with `TOO_MANY_FIELDS`: the person
  presses it.
- **`follow`** opens the address the person was shown. If the link changed meanwhile, the answer is `PAGE_CHANGED`.
- **`open`** never writes over a tab the assistant may not act on: it makes a new tab. When the page was opened but may not
  be read yet, the answer says so and carries `grant`, and the chat then asks the person.
- **`back`, `forward`, `reload`** and the tab changes are the browser's own operations, never the page's.
- **Bookmarks and history.** The bookmarks are `~/Bookmarks.html`, a format other browsers import. The history the tools
  search is a small file of their own (`history.tsv`) with the pages a command moved to and could also read in that same
  call (`open`, `follow`, `back`, `forward`, `reload`). A page the person opens, or one read later with `browser read`,
  is not added. No search words, and nothing while the person has paused it. `browser history` is always asked first.

### One call, one time limit {#call-time}

The host gives an application 30 seconds to answer a request, and one browser call may have to wait several times: for the link, the browser, a page, its reader. So the waits that only look are cut 25 seconds after the call began (`CALL_WAIT`). Before something that changes a page or the browser, `room` in {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#room}} checks that its whole wait still ends before 28 seconds (`HARD_WAIT`). If it does not, nothing is done, and the answer is the one that action already gives when it fails with no effect, such as `PAGE_NOT_ANSWERING`.

`PAGE_NOT_READY` means something else: the action was done and its page is still coming, so the next step is `browser.read`. And when lack of time cut the wait for a page, a page that did not change is never given as the new one.

### Where an open goes {#routing}

{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#open_}} looks at who asks and what for.

| Who opens, and what | What happens |
| --- | --- |
| anyone, no address or only a name such as "Firefox" or "the browser" | OSYR Browser is shown, started if needed ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_firefox}}) |
| the person (Super+O, a terminal's link, `osyr browser open`, a view's button), an address | the launcher's `--open` ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#person_open}}): it starts the browser with the address, or gives it to the one that runs |
| the assistant, an address | through the link; a closed browser is started first with no address ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_started}}), and a restored tab is never written over |

A browser OSYR does not have (Chrome, Chromium, Edge, Safari) gives `NOT_ON_OSYR`, and nothing is searched. More words ("firefox
download") are a search. A command counts as the assistant's when the chat's environment variables are set, unless it comes
from a view's button. The launcher takes no address from the assistant. If the person's open reaches a running browser that
cannot be given the address, the result says so (`delivered: false`).

**Staying where the person is.** When the person spoke or typed from another window ([[voice-anywhere#away]]), the chat
sets `FALKEN_STAY=1` in the application's environment
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#quiet}} reads it). Then `open` does not focus
the browser's window, and a browser it has to start is placed without moving the person. A call with `screen` true (the
person asked to see it) moves them as before. OSYR cannot know whether the browser
moved the screen itself, so the hint says not to claim the person stayed (`FX_STAY_HINT`). A tab switch that the browser did
not make fails with `FIREFOX_NO_SWITCH` instead of saying done.

**Where the browser's window is.** `browser open` and `browser tabs` add the place of the browser's window to their
result's data: `desktop`, `screen` and `desktop_shown`, read from sway by
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#desktop_fields}} (through `desks.where_pid`,
[[the-box#desktops]]; of several windows, the one looked at last). With no sway or no window yet, the fields are left out.
The reason is a real conversation of 22 Dec 2026 that asked "where is the browser?" six times and got no word of desktops.

### What the browser asks about {#browser-asks}

These questions come on top of the permission to act in the page ([[falken-apps#grants]]). They are the host's ordinary
questions about a risky action, and they show what will happen.

- **Every press is asked**, and so is every tick or choice in a form and every switch or close of a tab
  ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#preview_tabs}}), because the person's
  accounts are signed in there. A plain press counts as `send`.
- **What the question says** comes from what the page's element says about itself
  ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#press_risk}}): that it looks like a payment, or
  that it sends, deletes, gives a permission or stops something.
- **The element's own words only**: its text, `aria-label`, `aria-labelledby`, `title` and the `alt` of a picture in it
  (`own` in `reader.js`), never the page's title. `words_risk` reads them against word lists in OSYR's seven languages
  (`PAY_WORDS`, `DELETE_WORDS`, `STOP_WORDS`, `GRANT_WORDS`, `SEND_WORDS`), ignoring case, accents, invisible
  characters and look-alike letters. `judged_words` adds the words that decided to the question when they are not the
  ones on show.
- **Buttons and links differ.** On a button a word counts wherever it is. A link is mostly navigation, so there it
  counts only as the label's action (its start, or the start of a part of it; in German also its end). Some whole labels
  are plain, such as "continue reading" or a cookie banner's "accept all" (`PLAIN_LABELS`, `LINK_PLAIN`).
- **Forms.** A card field or a payment address is `spend`. Any other form that sends is `send`, except a `get` to the
  same site with no sensitive field, which is judged by its button's words.
- **Links by their address too.** `path_risk` looks for words such as delete, logout, confirm or subscribe in the path,
  in a route after `#` and in values such as `action=` (`PATH_WORDS`). `follow` then asks, showing the address.
- **Tab numbers** are those of the list the assistant was last shown: if the tabs changed, `switch` and `close` answer
  `TABS_CHANGED` and nothing is done.

The word lists are words, not understanding: a button named otherwise is asked about as a plain press. What the chat asks
about web addresses after a page was read is in [[assistant#after-firefox]].

## The link to OSYR Browser {#firefox}

The link is the only way from the assistant to a page. It listens on two sockets in
`$XDG_RUNTIME_DIR/falken/browser`, a folder only the person can enter: `control.sock` for OSYR's programs (the application,
the chat, the launcher, the vault) and `engine.sock` for the browser's native host.

- **The extension** is in {{dir:package/falken-browser-ext/firefox/src/}}: id `falken-browser@osyr.org`, not allowed in
  private windows. `background.js` keeps the native port open and one port per page it reads. **No page has a script of it
  until the link says so**: the background then puts `policy.js`, `reader.js` and `content.js` into that one tab, main frame
  only, http(s) only. `rules.js` holds the checks as plain functions so that the tests can run them. The package
  {{dir:package/osyr-browser-ext/}} packs it all with `firefox/pack.py` into one file in the browser's own read-only folder,
  `/usr/lib/osyr-browser/browser/extensions/falken-browser@osyr.org.xpi`. A page the browser keeps for "back" lets go of its
  port (`pagehide`) and links again when it is shown (`pageshow`).
- **The native host** is started by the browser through the manifest
  {{file:board/osyr/rootfs-overlay/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json}}, which allows only
  that extension. It listens on nothing: it connects out to the link and relays one JSON message each way. Whatever the
  extension sends is untrusted: only a known shape is passed on (an answer to a request still waiting, a tab's list of
  documents, a tab that moved to another site), and addresses must be http(s). Each time it starts, it also puts the
  browser's processes back at their place when memory runs out (800,
  {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host#browser_place}}), because the
  browser writes 0 for its own main process as it starts ([[login-and-session#memory]]). Values are only raised, and
  the host's log says `placed`, `place_kept` or `place_refused`.
- **Who may connect as the host.**
  {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#host_peer}} accepts a process only if it is the
  person's, is the system Python running exactly the host file with the manifest and the extension id, and its parent is the
  person's OSYR Browser. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#browser_process}} decides
  that last part: the program in `/usr/lib/osyr-browser`, root's and writable by nobody else, with exactly the arguments the
  launcher gives (so no debugging or automation switch) and an environment with only names the launcher or the browser's own
  restart sets. `osyr-browser` is a small stub that turns into `osyr-browser-bin` in the same process, so
  `firefox_launched_as` accepts either.
- **Which tab.** A page is known as `fx.<tab>.<document>` and its tab as `f<number>`. The tab the tools work on is the one
  on show in the normal window used last. A private window is never listed or read: with one in front the answer is
  `OTHER_BROWSER_NO_PAGE`.
- **"Not open" is said only when it is so.** The rule is in
  {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_view}}: the browser is not open only when no
  host is connected and the browser does not run. A slow, busy or unreadable answer is `PAGE_NOT_ANSWERING`.
- **A tab that stays behind.** The browser changes no tab while a window of its own is open over the page. The answer of a
  new tab says whether it is in front; if not, `browser open` says so (`FX_BEHIND`), and the next read says it shows the tab
  on show (`FX_READ_NOT_NEW`).
- **Filled passwords stay hidden.** The link keeps the passwords the vault filled, in memory only, and replaces every copy
  of one, whole or in pieces of 4 characters or more, with `[hidden]` in every answer (`hide_all`). It catches plain copies
  only: a page could still write a password encoded.
- **The vault fills through the same way**, by the person's key in the vault's window, only into the active tab of the
  normal window used last, and only an entry of exactly that tab's origin. The vault, the extension's background
  (`fillCheck` in `rules.js`) and the page's script each check the origin. This injection of the reader serves the sign-in
  form only and gives the assistant nothing. What the vault does is in [[everyday-tools#passwords]].
- **For the `front` tool only**, `browser tabs` adds `looked_pid`, the browser's process number, when the chat sets
  `FALKEN_FRONT=1`; the chat never gives it to the model ([[voice-anywhere#front-tool]]).
- **What is logged.** The link writes fixed words in `browser-link.log` and the host in `browser-host.log`, never an
  address, a title or what a page said. A link that takes a host tells it `{"linked": true}`; a second browser gets
  `{"refused": "second_browser"}`, and the host logs that reason once.

**How long the link lives.** The application or the launcher starts it when it is needed (`ensure_link`), and so does
the password vault, for a fill with the browser in front. It ends by itself.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.busy}} says when it still has
something to live for:

- the browser whose host connected last still runs, even in the seconds between two hosts. The filled passwords stay hidden,
  and an address the person opens finds a link, even if the assistant was never used;
- a permission of the person's still holds: a slow model may think longer than the link's idle time between the yes and the
  work;
- an address the person opened is being handed over.

With none of these it ends 15 seconds after the last request (`IDLE_END`). A tool call that has to start it waits up to 30
seconds (`LINK_WAIT`), cut to what the call has left ([[falken-apps#call-time]]).

### The permission, asked each time {#grants}

There is no setting that lets the assistant into the browser. When a command needs a page it may not see, the application
does nothing and answers `NEEDS_GRANT`. The chat, never the application, asks the person, in words OSYR fixes:
"Let the assistant read the page on https://example.org in OSYR Browser, for this request only?"
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#grant_question}}). The site in it is the one the link sees
in the tab at that moment. For a model on another computer, the question adds that what is read is sent to it. It is
answered with the keyboard only. A no holds for that site until the request ends.

| Kind | What the yes allows |
| --- | --- |
| `read` | reading that tab while it shows that site |
| `act` | reading, and also pressing, writing and moving between pages there |
| `list` | seeing the title and address of every open tab; without it `browser tabs` gives only how many there are and the site of the one in front (its full address if this request may already read that tab) |

The yes is a **grant**, kept in the link's memory and never on disk
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.grant}}). A `read` or `act` grant is for one
request, one tab and one origin (scheme, host and port), and the link asks the browser for the tab's origin again before each
use ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.allowed}}). It ends when the request
ends, when the tab goes to another origin, after 10 minutes (`GRANT_LIFE`), when the chat that asked ends, or when the host or
the link goes. The extension then takes its reader out of the tab. A `list` yes names no tab: it is for the request alone.

**Who is asked, and who is not.** The link finds out who is asking from the kernel and `/proc`, never from what the request
says ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#requester}}):

- **the person's own command**, typed in the foreground of a terminal with no mark of the assistant on it or above it, needs
  no grant. The reader stays in that tab for a minute (`PERSON_LIFE`);
- **the vault** needs none either, but may only ask for the sign-in form and fill it;
- **everything else is the assistant** and needs a grant.

Only the chat can record a grant (`chat_identity`). The request's *ticket*, a random number, travels in a file in memory that
only the programs the chat starts inherit (`FALKEN_GRANT_FD` holds just the file's number), so no command line shows it, and
it counts only from an application that chat started (`own_application`).

:::why
A yes that lasted would also cover pages and tasks the person was not thinking of when they answered, with their accounts
signed in. So each request asks again, and the yes is tied to the site the question named.
:::

### An address the person opens: "person-open" {#person-open}

An address the person opens needs no grant: it becomes a new tab in the browser that runs, and nothing is read. The browser
runs with `--no-remote`, so no other program can hand it an address, and the launcher goes through the link.

The request (`{"op": "firefox", "tabs": "person-open", "url": ...}` on `control.sock`) is served only to the launcher
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#launcher_peer}}): same user, the system
Python, the launcher's exact command line with that very address, and no chat session in its environment. Anyone else
gets `NOT_THE_LAUNCHER`. Then come a limit of `OPENS_MAX` (8) opens in `OPENS_WINDOW` (10) seconds (`TOO_MANY`), the
link's own address rule (`BAD_ADDRESS`), and `HOST_GONE` when no host is connected (the launcher asks again for up to 8
seconds, which is not counted twice). Of the browser's answer only ok or one of a fixed list of codes (`OPEN_CODES`) is kept.

The tests: `tests/browser_cases.py`, `tests/grant_cases.py`, `tests/browser_linkwait_cases.py`, `tests/stay_cases.py`,
`tests/otherbrowser_b_cases.py` and `tests/otherbrowser_engine_cases.py`, and the `[other-browser-b]` and `[browser-grants]`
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

The editor's page is shown by a second copy of OSYR Browser with a profile and a home of its own, thrown away at the end:
nothing of the person's browser is read or written
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/diagrams/diagrams_editor.py#engine_command}}). The helper is its proxy
and refuses every other site. It is started only inside a Landlock domain (a fence of the kernel's) that lets it connect by
TCP to the helper's port and nowhere else. Without that fence, or if someone else could change the browser's program, the
editor does not open. The browser's bar is hidden while its one tab is the editor's. When memory runs out, this copy is ended
as early as web pages are (`ENGINE_OOM_ADJ`, 800; [[login-and-session#memory]]). The browser writes 0 for its own main
process as it starts, so before the helper closes the files to itself it starts a small program (`place_engine`). This
gives 800 back to every process of the person that runs a program from the browser's folder, a few times while the
engine starts, for about four minutes, and ends.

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
- The assistant reads or acts in a page of OSYR Browser only with the person's yes for that request; opening an address needs
  none. The link tells the person's programs from the assistant's by what the kernel shows. A program of the person's own that
  imitates the launcher, the chat or the vault is outside what this protects against.
- An application is trusted code of the image. The host does not sandbox it; the rule is that it does what it declares.
- Risk is declared by each application; the host believes it (except for `risk_by_preview`, where the preview decides).
