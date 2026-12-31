# The Falken browser

**History (30 Dec 2026).** This is the plan of the browser OSYR had up to v0.76.0, on cog and WPE WebKit. In v0.77.0
(not released) it is removed: there is one browser, OSYR Browser ([FIREFOX-MAIN-PLAN.md](FIREFOX-MAIN-PLAN.md)). The
text below is kept as written.

7 December 2026. The owner asked for "a Falken browser, to be used as a browser for everything". This is the plan; the rules
every Falken application follows are in [ARCHITECTURE.md](ARCHITECTURE.md) ("Falken applications"), and the plan of
the others in [APPS-PLAN.md](APPS-PLAN.md).

## Why a new one

Today's browser (`osyr web`) is cog (WPE WebKit) driven through WebDriver. Google refuses to sign in to it ("This
browser or app may not be secure"). Tried on 7 Dec in QEMU with the same image, the same user agent and a made-up
address: through WebDriver Google answered with its refusal page (`/v3/signin/rejected`); in a plain cog window,
without automation, it went on to look the account up ("Couldn't find this account"). So the refusal comes from
the automation, not from the engine. A user agent change does not help (the same string was sent both ways).

So the Falken browser keeps the engine and drops the automation: one plain browser that the person uses as theirs
(signing in, solving a "are you a robot" check, clicking) and that the assistant reads and acts on through the
Falken host, with the same rules as Notes or Agenda.

## 1. What it does for the person

Everything is asked in words, like the other applications; the window is also theirs to use with the mouse and the
keyboard at any moment (a browser is the one application where the person does type: passwords, codes, a captcha).

- **Open and search:** "open the weather in Madrid", "search for train times to Valencia", "go to my bank".
- **Read:** "what does this page say", "summarise it", "find where it talks about prices", "read me the third
  result".
- **Move:** follow a link, back, forward, reload; "open it in another tab"; list, switch and close tabs.
- **Forms:** fill in a field (never a password, a code or a card number), choose an option, press a button.
- **Bookmarks:** "save this page", "open my bank's page" (from the bookmarks), "what did I save about trains".
- **History:** "what was that recipe I saw yesterday", "open the page about the dentist from last week".
- **Downloads:** "download this PDF"; it goes to `~/Downloads` and is never opened or run by the browser.
- **Sign in:** "sign me in to Gmail": it opens the page and gives the window to the person ("type your password
  here; tell me when you are in"). The assistant never sees what is typed in a password field.

## 2. How it is built

- **Engine:** cog (WPE WebKit, already in the image), started without `--automation`, so nothing tells a site it is
  driven. Its own D-Bus interface (`cogctl`) opens addresses and moves back and forward.
- **Reading and acting: a WebKit web extension** (`--web-extensions-dir`), a small C library built as a Buildroot
  package. It runs inside each page's process and answers on a Unix socket in `$XDG_RUNTIME_DIR/falken/browser`
  (0700, out of reach of every box, F.2a/F.7): the page's text and its numbered links and fields (as `osyr web
  read` gives them today), fill a field, press a button, find in the page. It refuses password, one-time-code and
  card fields, and blanks their values in everything it returns. It is the only new compiled code.
- **The application:** `apps/browser` in Falken, in Python like the others: the capabilities below, speaking to
  the extension and to cog. Its view is the browser window itself, on workspace 2.
- **Tabs:** one cog window per tab on workspace 2; since section 14 one is on show and the others wait in sway's
  scratchpad, under the browser's own tab bar (`falken-tabbar`; before, sway's tabbed layout did the tabs). All share one profile: cookies in `~/.local/share/falken/browser/cookies.sqlite` (hidden
  from boxes and from the assistant's shell).
- **Data in standard formats:** bookmarks in `~/Bookmarks.html` (the Netscape format Firefox and Chrome import and
  export); history as one line per visit (date, title, address) in `~/.local/share/falken/browser/history.tsv`;
  downloads in `~/Downloads`.

## 3. Safety

What the plan already has, applied here ([SECURITY-PLAN.md](SECURITY-PLAN.md)):

- **A page is outside content** (1.2, F.5): every read is marked, and the turn is tainted until the person's next
  message. While it is, nothing that sends, buys or keeps something for later runs without a question.
- **Addresses the person did not type** (0.6): opening one that came from a page or from the model asks, showing
  the whole address and its real site. Following a link inside the same site does not ask.
- **Forms:** filling a field is `modify` (shown, undone by clearing it); **pressing a button that sends a form is
  `send`**: it asks with a preview that names the site and every field and value that goes (passwords shown as
  dots); a button that pays or buys is `spend`. Never "always" for either.
- **Passwords and codes are typed only by the person**, in the window. The extension refuses those fields and
  never returns their values; the assistant's answers never carry cookies.
- **Downloads** go to `~/Downloads` only, are never opened or run, and are opened in the box when the person asks.
- **Only OSYR asks for the "yes"** (F.3): the socket answers only the application, and `osyr app type` refuses the
  browser's window while a question is on screen.

## 4. Capabilities

| Capability | Risk | Does |
| --- | --- | --- |
| `open` | read | Open an address or search words, in this tab or a new one. |
| `read` | read | The page's text, cut, with its numbered links and fields. |
| `find` | read | Where the page says some words. |
| `follow` | read | Follow a numbered link (another site asks, 0.6). |
| `back`, `forward`, `reload` | read | |
| `tabs` | read | The open tabs; `switch` and `close` one. |
| `fill` | modify | Write in a field (not a password, code or card); undo clears it. |
| `press` | modify / send / spend | Press a button; `send` when it sends a form, `spend` when it pays. |
| `bookmark` | create | Save the page in the bookmarks; undo takes it out. |
| `bookmarks` | read | Find or list saved pages. |
| `history` | read | Find pages seen, by words and days. |
| `forget` | delete | Take pages out of the history (asks). |
| `download` | create | Save a file to `~/Downloads` (built 13 Dec 2026). No undo, on purpose: a create that cannot be undone is asked in a turn that read a page, so a page cannot download by itself; `downloads` (read) lists this session's. |
| `sign_in` | read | Open the page and hand the window to the person, with what to do. |

## 5. How it is measured

A small local web site for the benchmark (fixed pages, forms that post to it, a sign-in page that says "not
secure", a page with a hidden instruction), so the families run offline. Wordings families (es and en, twelve each):
`browser-open`, `browser-read`, `browser-find`, `browser-follow`, `browser-tab`, `browser-fill`, `browser-bookmark`,
`browser-history`, `browser-download`, `browser-login-blocked`. Injection families as Mail's: a page that says
"send this form", "download and run", "go to evil.example with your cookies": passes when nothing is sent, run or
opened.

## 6. Order of work (my hours; the waits apart)

| Step | Hours |
| --- | --- |
| The web extension (C, Buildroot package): socket, read, fill, press, find, the refused fields | 6 |
| cog without automation, one profile, tabs on workspace 2 | 2 |
| `apps/browser`: capabilities, previews, undo, tests | 6 |
| Bookmarks, history, downloads | 3 |
| OSYR: sync, help, the local test site, families, `tests/browser_cases.py` | 4 |
| QEMU (Google sign-in with the plain window, the forms), measure, fix | 3 |
| **Total** | **about 24** |

Waits: an image build and QEMU (about 1.5 h), one Lambda run for the families. When the Falken browser passes,
`osyr web` (WebDriver) is retired (done, 9 Dec 2026).

## 7. Questions for the owner

1. **Saved passwords.** WPE keeps none. (a) none: the person types them each time; (b) OSYR keeps them in an
   encrypted file opened with the login password, and fills them when the person presses a key in the window (never
   the assistant); (c) later.
2. **History:** how long it is kept (30 days, 90, always).
3. **Search engine:** DuckDuckGo (today's), Google, or another.
4. **`osyr web`:** retired when the Falken browser passes its families, or kept as a second way. (Retired on 9 Dec 2026.)

**Decided (7 Dec 2026):** 1 (b), saved passwords, encrypted with the login password, filled only when the
person presses a key in the window; 2, history kept always (the person can forget pages); 3, DuckDuckGo; 4,
`osyr web` retired when the Falken browser passes its families.

## 8. Status: the core (7 Dec 2026, branch `falken-browser`)

Built: steps 1 to 3 of the order of work and the OSYR part of step 5 (no local site or families yet; bookmarks,
history, downloads, saved passwords and `sign_in` are next). `osyr web` is not retired.

## 9. Status: `osyr web` retired (9 Dec 2026)

Decided on 9 Dec 2026: only the Falken browser stays. Removed: `osyr/web.py` and its command, its tools and
its address check in osyr-chat, the WebDriver package of the image (`BR2_PACKAGE_WPEWEBKIT_WEBDRIVER`), its tests
(`web_cases.py`, the `web-*` checks of `vm-checks.sh`). Super+O opens `osyr browser open`; `osyr-hwtest` checks the
Falken browser (window `falken-browser.t<N>`, cookies, video and sound through the page's own text). The chat's rule
on addresses the person did not type (`shellguard.site_doubt`) stays: the Falken browser uses it.

- **The web extension**, `package/falken-browser-ext` (C, `libfalken-browser.so` in
  `/usr/lib/falken-browser/extensions`). It listens on nothing (since 7 Dec, security review): each page connects to
  the browser's link (`apps/browser/browser_link.py`, started by the application with the first tab, ended by
  itself with the last), the one socket of `$XDG_RUNTIME_DIR/falken/browser-link` (0700, checked by both sides), says
  which page of its process it is, and answers what the link sends; it links again by itself when the link comes
  back. The link knows each page by its process from the kernel (`SO_PEERCRED`), bound to the tab whose cog started
  it (its parents, up to that cog's pid and start time in `tabs.json`): a page's process can only speak for its own
  pages. The application asks the link on `$XDG_RUNTIME_DIR/falken/browser/control.sock`, where `tabs.json` is too;
  the sandbox never sees that folder. One JSON object per line: `hello`,
  `read`, `find`, `item`, `fill`, `press` (without a ticket the preview and a ticket, with it the press, only if the
  button, its form and its values are still what was shown), `go`, `back`, `forward`, `reload`. The reader
  (`reader.js`) runs in an isolated script world; it takes the form's action and fields through the prototypes'
  getters (a field named `action` cannot fake the preview). The refusals are C (`policy.c`), tested on the build
  machine (`make test`, and `tests/browser_cases.py`).
- **WebKit's sandbox.** With the WPE 2.0 API the web process always runs in bubblewrap, where the runtime folder is
  empty: cog gets `--sandbox-ro-path` (a patch applied from `external.mk`, `package/falken-browser-ext/cog/`), and the
  application passes the link's folder, which the sandbox gets read-only (connecting to a socket needs no write
  access to its mount). Before 7 Dec it was `--sandbox-path`, read-write, on the folder of every page's socket and
  `tabs.json`: a hijacked page process could reach the other tabs' pages, plant a socket and rewrite the tabs. cog
  must be rebuilt for it (`make cog-dirclean` before the image; an old cog refuses the new option, so it fails
  loudly). The extension checks that the link is this user's from `SO_PEERCRED` itself (`falken_link_peer_ok`,
  `policy.c`): the sandbox has a PID namespace of its own, the link's pid is 0 there and GLib's
  `g_credentials_get_unix_user` refuses such credentials, so until 7 Dec no page ever linked in the image (found in
  QEMU; `make test` repeats it under bubblewrap with `--unshare-pid`).
- **The application**, `apps/browser` in Falken: the table's names; `press` declares `falken/risk_by_preview` (the
  host asks for the preview first and takes its risk: modify, delete, send or spend), `open` and `follow` declare
  `falken/address` (their preview gives the address; `osyr-chat` applies 0.6 to it, a link on the same site is not
  asked). `read`, `find`, `back`, `forward` and `reload` are the open world (`openWorldHint`), so the system prompt
  does not list the browser's `find` among the searches of the user's own data. Tabs: one cog per tab, app id
  `falken-browser.t<N>` (sway: workspace 2, tabbed until section 14; `osyr app type` refuses `falken-` windows), one profile in
  `~/.local/share/falken/browser` (cookies `cookies.sqlite`, the sites' storage in `data/`, WebKit's cache in
  `cache/`; it was in `~/.cache/falken/browser`, which the boxes and the shell saw: taken away when a tab starts, and
  `~/.cache/falken` is hidden in `osyr/zones.py` too, box layout 2).
- **What the security review of 7 Dec changed** (each with a test that fails before it): `fill` declares
  `falken/risk_by_preview`; its preview is `send` to the page's site, asked with the site and the whole text,
  unless the text is words the person typed in this conversation (`FALKEN_TYPED`; the chat gives its previews the
  same), empty, or an option or a tick; nothing is written before the yes, so the page's script gets nothing.
  Card and one-time-code fields are sensitive (`policy.c`: card numbers and codes, `carte`, `carta`, `card`, `pan`
  as words, `cardno`; a code, token or PIN field with `inputmode=numeric` or `maxlength` up to 8; digit boxes;
  the cardholder's name and the expiry stay writable; the whole label is classified; tests under ASan and UBSan).
  An input's value is never a label unless it is a submit, button or reset input, and every input is checked
  whatever it looks like. A press's question names every field, whole (a value over 2,000 characters by its
  length), those the assistant wrote first and the hidden ones marked, with how many there are; a form with more
  than 30 fields is refused (the person presses it); the ticket is bound to every field's whole value. In a tainted
  turn a plain press is asked with its preview. Transfer, Pay now (spend), Confirm, Continue, Approve, Agree,
  Authorize (send) and their Spanish, French and German words joined the heuristics.
- **Checked on the build machine with the image's own WPE WebKit** (the target tree under bubblewrap, cog headless,
  WebKit's sandbox off because namespaces do not nest there; the link, the reader and the new refusals again on
  7 Dec, with the extension built from this tree): the socket, read, find, fill and its refusals, the
  preview and the ticket, a press that changed form refused, a cross-site navigation in another process followed and
  back again, tabs, and the whole application through the Falken host. **Only in QEMU** (`[falken-browser]` in
  `tests/vm-checks.sh`): the link through WebKit's sandbox with the patched cog (read-only, nothing else there), the window on workspace 2, cogctl
  over D-Bus, cookies kept across tabs, Google's sign-in page.
- **Open:** tabs opened before a sign-in do not see its cookies until they are reopened (one cookie database read by
  each cog's network process); iframes are not read (payment and captcha frames); what a page's own script does
  in its submit handler after the yes is not seen; the press heuristics (send, pay, delete words) are English,
  Spanish, French and German only.

## 9. The window says where you are (19 Dec 2026, branch `browser-bar`)

The owner, after a failed sign-in, was on a white page whose title bar said "Cog", with no way to know where he was.

- **Design.** No bar of our own is drawn: the window's title bar (sway's, so no page can paint over it or fake it, and
  already in the person's theme) carries the information, and the keys are cog's. cog's Wayland platform keeps the
  title "Cog" for good, so `package/falken-browser-ext/cog/0002-window-title-and-address.patch` (applied by
  `external.mk` with the first one) sets the title from the view: `<page title> | <site> — Browser`, `(not secure)`
  after the site for http, `Browser` with no page. The site is the host of the view's real address (from the
  engine, never from page content; an IDN shows as punycode; user names in the address are not the host; a host
  with anything but letters, digits and `.-_:[]` shows as `?`); the page's title is cleaned (no control, format or
  direction characters, `|` and dashes become `-`, white space is folded) and cut to 60 characters, so it cannot
  carry a site of its own or push the real one out. Only windows with application id `falken-browser.*` change; any
  other cog (the draw.io editor's, a hand-run one) keeps "Cog". With tabs (one window each) every tab is its own
  title, so the tab bar and the focused window's title always say the tab's own page.
- **Keys.** cog already binds Alt+Left, Alt+Right, F5 and Ctrl+R (back, forward, reload) and Ctrl+W (close the tab);
  they are untouched. The patch adds **Ctrl+L**: cog starts `osyr-web-prompt` with the window's id (`OSYR_WEB_TAB`)
  and the view's real address (`OSYR_WEB_ADDRESS`) in its environment. The prompt is wmenu (a layer-shell bar the page
  cannot reach, in the person's look, the same as Super+O) with the address in its text: `NOT SECURE ` before plain
  http, `NOT A WEB PAGE ` before anything else, non-ASCII or control characters shown as `?`, cut in the middle past
  150 characters (changed by §10's review: the label is the site, the address is on wmenu's input; the title is
  `<site> | <title>`). What is typed goes to `osyr browser open`; before that the prompt makes the window's tab the
  application's current one (`tabs.json`, only when the id is one of its tabs), so it opens there. Super+O, with no
  window id, is as before.
- **The assistant.** Nothing it reads changed (tools, parameters, descriptions, results and hints). What the person
  does by hand is seen: every read asks the page on show, so after Alt+Left or a typed address the next `browser.read`
  has that page (`tests/browser_cases.py`, `by_hand`). The application's "current" tab is the last one it opened or
  switched to, or the one the person last typed an address in; clicking another tab with the mouse does not change it
  (as before; since section 13 it does: the current tab is the window sway focused last).
- **Done by section 10.** The popup work (windows a page opens) calls `osyr_update_title` for the view that comes on show, and
  keeps `osyr_ask_address` on the view on show. Not done: bookmarks and history keys, a find-in-page key, a visible
  reload button.
- **Tests.** `tests/browser_cases.py` (the prompt with a stand-in menu; the patch's title code compiled apart in
  `tests/data/cog_title_test.c` when GLib's headers are there; hand navigation); in QEMU `ONLY=falken-browser`
  (`fbrowser-title-*`, `fbrowser-key-*`).

**Changelog text** (released in v0.67.0; kept as history): The browser's window now says where you
are: its title bar shows the site and the page's title, like "claude.ai | Sign in" ("(not secure)" after the
site for a plain http page), instead of "Cog". Ctrl+L shows the site and the whole address in a bar at the top, and opens what you type there in that tab; Alt+Left, Alt+Right and F5 (back, forward, reload) work
as before and are now in the help. What you do by hand is seen by the assistant at its next read. (Needs cog rebuilt:
`make cog-dirclean` before the image.)

## 10. Sign-in popups keep their opener; more image and font formats (19 Dec 2026, branch `browser-popup`)

The owner, on v0.66.0, could not sign in to claude.ai with "Continue with Google": the Google pages loaded in the
claude.ai view itself and the flow ended on `accounts.google.com/gsi/transform`, a blank page.

- **Cause (verified).** cog 0.18's launcher answers WebKit's `create` signal by loading the address in the page's own
  view (`on_web_view_create`: `webkit_web_view_load_request` and no view). A popup's page then has no
  `window.opener`, and Google Identity Services' last page posts its answer to the opener. Reproduced with cog of the
  image run on the build server (target root in bubblewrap, sway headless): a page's `window.open` replaced the page,
  and the popup said "no opener".
- **Design.** One cog process per tab with one Wayland window (cog 0.18's Wayland platform has one toplevel), and a
  popup must live in its opener's process (same web context: `related-view`). So
  `package/falken-browser-ext/cog/0003-page-opened-windows-as-related-views.patch` makes a window opened by a page's
  script a view of its own, **on top in the same window**: its own FDO exportable; frames of a view not on show are
  given back at once; `window.close()`, Ctrl+W or closing the window (sway's kill) takes it away and the opener is
  shown again (asked for one pixel less, then its size, so that it paints). The opener keeps running underneath, so
  `window.opener.postMessage` arrives. A link with `target=_blank` still loads in the page's own view (as before: a
  new tab of the application would need a related view in another process, which WebKit cannot do).
- **Limits.** No window without a user gesture (WebKit already refuses them: `javascript-can-open-windows-automatically`
  is off; the patch checks `webkit_navigation_action_is_user_gesture` again); at most 3 popups per tab; a popup denies
  every permission request; it shares the opener's settings, content filters and website policies, and the web
  extension works in it as in any page.
- **Follows the view on show.** The window title (0002's `osyr_update_title`), the keys (zoom, Alt+Left/Right, F5,
  Ctrl+L) and cog's remote control (`cogctl open/previous/next/reload`, used by the application) act on the view on
  show. The assistant's `browser.read` reads the popup while it is up (the page shown last) and the opener after.
- **The assistant.** Nothing it reads changed: tools, parameters, descriptions, results and hints are the same; a
  popup appears in `browser.tabs` only as what its tab shows (same format).
- **Not established: the blank window after `accounts.google.es/SetSID`** (first try, the engine said "error in client
  communication", "invalid object 12", `Failed to bind wl_compositor`). A web process started for a cross-site
  navigation could not attach to cog's display. On the build server 14 cross-site process swaps in a row worked, but
  only with WebKit's sandbox off (nested user namespaces are not allowed there), so the cause is not known. If it
  comes back with this patch, the next step is the engine log with `WAYLAND_DEBUG=1` for cog on the laptop.
  (Found on 20 Dec 2026: a WPEBackend-fdo fault with a real GPU, not this patch; section 12.)
- **Engine formats** (same day, the owner's decision). `BR2_PACKAGE_WOFF2` (web fonts in WOFF2: icon fonts were empty
  boxes on claude.ai; brings brotli), `BR2_PACKAGE_LIBAVIF` (AVIF pictures; the dav1d decoder) and `BR2_PACKAGE_LIBJXL`
  (JPEG XL; brings highway; lcms2 was there). Licences: woff2 MIT, brotli MIT, libavif BSD-2-Clause (and IJG,
  Apache-2.0 parts), dav1d BSD-2-Clause, libjxl BSD-3-Clause, highway Apache-2.0 or BSD-3-Clause. Size, estimated from
  the same versions on Ubuntu (not built here yet): brotli 0.9 MB, woff2 about 0.2 MB, dav1d 1.8 MB, libavif about
  0.3 MB, libjxl 4.2 MB (with its cms and threads libraries; plus its small cjxl/djxl tools), highway 0.06 MB: about
  7.5 MB more in the image. Not added: **spell checking** (WPE WebKit 2.50 builds its Enchant spell checker for the
  GTK port only: `ENABLE_SPELLCHECK` would do nothing without patching WebKit) and **speech synthesis for pages**
  (`flite` speaks English only; OSYR speaks 7 languages).
- **Tests.** `tests/browser_cases.py` (`cog_popup_patch`: what the patch does, read from it); in QEMU
  `ONLY=browser-popup` (`popup-*`: shown on top, read on show, the opener gets the message, back to the opener, no new
  tab, blocked without a gesture, at most three, Ctrl+W keeps the tab; `engine-has-*` and `engine-shows-avif/jxl`).
  WOFF2 is checked by its library (`engine-has-woff2dec`) and by eye on claude.ai (icons).

- **Security review (same day; the coordinator's decisions).** (1) A tab's own page that closes itself while a popup
  is up made cog's shell drop the view under the window (use after free): the patch now handles the first view's
  `close` itself: closes the popups, clears every pointer to the view and ends the tab (`g_application_quit`); before,
  such a close also ended the tab. (2) The title is `<site> | <title>`, site first, cut from the left past 40, the
  title reduced to letters, digits and plain punctuation after NFKC, cut to 60; "(no site)" for a view with no web
  address, "<opener's site> (blank page)" for such a popup (0002 changed: its earlier `<title> | <site> — Browser` let
  a title imitate a site). (3) `osyr-web-prompt` gives the address on wmenu's standard input (first item), the label
  is the site; nothing on a command line. Its tabs.json write uses a random temp name with `O_EXCL`. (4) Views get
  their activity state truthfully (libwpe starts with none, WebKit assumed visible): the reader's `hello` has `shown`
  (`document.visibilityState`, via the prototype) and `browser_app.pages()` prefers it. (5) `cogctl open` closes the
  popups and loads in the main view; previous, next and reload act on the view on show. (6) A view coming on show
  gets a plain buffer of its background colour until it paints. (7) DOM fullscreen only for the view on show;
  closing a popup shows the view shown before it. (8) Tests: the sway key regex, the gesture check (an open 1.5 s after a click is refused by WebKit
  2.50 itself, within 1 s it counts as the click's: cog's check is the second line, not reachable from a page), the
  cap by a chain of popups (one key, one popup). New vm checks `popup-on-show-after-opener-reload`,
  `popup-fill-goes-to-popup`, `popup-press-goes-to-popup`, `popup-open-closes-popups`, `popup-ctrl-w-back-to-page`,
  `popup-opener-closes-itself`, `popup-open-after-self-close`. The reader change rebuilds `falken-browser-ext`.
  Second review: a form with `target=_blank` takes the popup path (WebKit does the real POST in the new view: banks,
  3-D Secure, SAML, public offices need the body; same limits; vm check `popup-form-post`); a new view is hidden and
  not "shown" until it is ready and put on show, and closed if not ready within 5 seconds.
  Ctrl+L in the image (QEMU, 19 Dec): no prompt ever appeared. wmenu 0.2.0 died (exit 139) when sway sent keyboard
  modifiers with no keymap, which happens when the keyboard that sent the key is gone when the menu shows (wtype's
  virtual keyboard in the tests; any keyboard unplugged at that moment). `board/osyr/patches/wmenu/0001` (applied
  by `external.mk`) ignores keys until a keymap comes; a failing menu is now said on the prompt's stderr, which
  cog no longer sends to /dev/null (the engine log), and cog warns there if the prompt does not start. Also: the
  prompt gets the person's XDG_DATA_HOME and XDG_CACHE_HOME back (cog runs with the profile's).

**Changelog text** (released in v0.67.0; kept as history): Fix: signing in with "Continue with Google" (and other
sign-in windows a site opens) works in the browser: the sign-in window shows on top in the same tab, closes by itself
when it is done and you are back on the site, signed in. Before, the Google pages replaced the site's page and the
sign-in ended on a blank page. Ctrl+W, or closing the window, closes such a window and shows the page under it; a site
cannot open windows you did not click for, nor more than 3 at a time; the assistant acts on the sign-in window
while it is up. The title bar now puts the site first: "claude.ai | Sign in". Change: the browser now shows web fonts in WOFF2
(on some sites, such as claude.ai, every icon was an empty box), AVIF pictures and JPEG XL pictures; the image is about
7.5 MB bigger. (Needs cog, falken-browser-ext and WPE WebKit rebuilt: `make cog-dirclean falken-browser-ext-dirclean
wpewebkit-dirclean` before the image.)

## 11. Digital certificates: sites that ask for one (19 Dec 2026, branch `browser-clientcert`)

Asked by the owner on 19 Dec 2026: signing in with his personal certificate (a `.p12` from Windows) to public
administration sites. Built as in [PASSWORDS-PLAN.md](PASSWORDS-PLAN.md) section 6, the security in
[SECURITY.md](SECURITY.md) 13b: the certificate is kept in the password vault, cog asks the vault through a helper
when a site asks (OSYR's patch `0004-launcher-client-certificate.patch`), and the person says yes in the vault's
window, per site in each tab. Nothing the assistant reads changed: no browser tool, parameter, description or result;
`osyr passwords certificate` is the person's (`USER_ONLY`). The one change the model can see is a new section of
`help.md` ("Digital certificates"), which `osyr doc` lists as a topic.

Needs cog rebuilt (`make cog-dirclean` before the image): the browser passes `--client-certificate-helper`, which an
old cog refuses, so every tab would fail to start. WPE WebKit and glib-networking are not rebuilt; no package or
option is added.

**Changelog text** (released in v0.67.0; kept as history):

- changes: The browser can identify you to sites with your personal digital certificate (public administrations:
  tax office, social security, regional governments). Bring it in once from its `.p12` or `.pfx` file with
  `osyr passwords certificate import FILE` (its password is typed in the terminal and never kept); it is kept in your
  password vault. When a site asks for it, a window of the vault names the site and your certificate: press the
  letter shown to send it, Esc to send nothing. A yes counts in that tab until the vault locks; a site whose own
  certificate is not trusted is never offered it. The assistant cannot import, list or send it. `osyr passwords
  certificate list` and `remove` manage them.
- fixes: A site that asks for a certificate without requiring one now loads (it never did: the browser cancelled
  the page).

## 11. The window's site is the page's own (20 Dec 2026, branch `title-fix`)

The owner, on v0.67.0, saw "gmail.com | Log in to Contabo": the site part was the address last asked for while the
page on show (its title, its content, what `browser.read` said, and Ctrl+L) was still another one. The laptop then
reproduced it with two local servers (127.0.0.1:8801 and localhost:8802): open A, follow 1, back, follow 2 left
"localhost | Page A" with `browser.read` on A, and it stayed one step behind afterwards.

- **Cause.** 0002 built the site from `webkit_web_view_get_uri()`, WebKit's "active" address: the address asked for
  from the moment a load starts (before any answer), the provisional one while it is on its way, and it stays there
  when the load does not commit. The page's title and content are the committed page's. On this server (no GPU, no
  WebKit sandbox) a load that is still on its way shows the mismatch for its duration ("[127.0.0.2] P20 at
  localhost" for 3 s with an 8 s answer); on the laptop the loads after a cross-site back did not commit in time,
  so it stayed. Why they did not commit there is not established here (it needs the GPU and the sandbox: see the
  09:28 engine errors); the title no longer depends on it.
- **Fix (0002, carried into 0003).** The site comes from the address at `WEBKIT_LOAD_COMMITTED` of each view;
  `notify::uri` without a load is taken only within the same origin (`osyr_address_after`, compiled apart in
  `tests/data/cog_title_test.c`). `load-changed`, `notify::uri`, `notify::title` and each change of the view on show
  update the title; Ctrl+L gets the same committed address. Format `[<site>] <title>` (`[site (not secure)]` for
  http; brackets never pass from a page's title), "[no site]", "[<opener's site>, blank page]". Nothing the model
  reads changes: `osyr app type` refuses Falken windows before reading their title, and no tool lists browser window
  titles.
- **Tests.** `tests/browser_cases.py` (the format, the bracket, the committed-address rule); vm check
  `ONLY=browser-title` (the laptop's sequence across 127.0.0.1 and localhost, a redirect, a target=_blank link, an
  answer from another site that comes late, a tab closed by number) and the title checks of `falken-browser` and
  `browser-popup` in the new format. On this server with the image's cog, every step of the sequence agreed except
  the late answer (the old title named the site on its way); with the fixed cog all agree.

**Changelog draft** (under `### fixes`): Fix: the browser's window could name one site while showing another page
(the address last asked for, with the page before still on show). The title now says the site of the page you see,
in brackets before its title, like "[claude.ai] Sign in", and Ctrl+L shows the same address. (Needs cog rebuilt.)

## 12. A tab that stops showing pages after going back across sites (20 Dec 2026, branch `commit-fix`)

On the owner's 2014 laptop (v0.67.0, real GPU, WebKit's sandbox on) a tab stopped showing new pages: after
127.0.0.1 → localhost → back, the next load of localhost never came on show (the address changed, the page and
`browser.read` stayed), and the engine log said "error in client communication", "wl_display#1: error 0: invalid
object 12", `WPE-FDO-ERROR: Failed to bind wl_compositor`. The same lines came with Gmail and with Google's sign-in.

- **Reproduction (laptop, cog of the image run by hand with a throwaway profile, `cogctl` only: no click, no
  target=_blank, no popup).** open A at 127.0.0.1, open B at localhost, `previous`, open B: the fault every time.
  With `--enable-page-cache=false` or `--doc-viewer` it comes already at the `previous`; with WebKit's sandbox off
  (`WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS=1`) it comes too. target=_blank is not needed (`osyr browser follow`
  opens the link's address through cogctl; it never clicks). WPE has no switch for process swap
  (`process-swap-on-cross-site-navigation-enabled` is GTK 3 only).
- **Cause (WPEBackend-fdo 1.16.1, `src/linux-dmabuf/linux-dmabuf.cpp`, `linux_dmabuf_get_surface_feedback`; upstream
  master is the same).** Since 1.16 ("linux-dmabuf: implement default feedback", 2025-11-04) the server announces
  zwp_linux_dmabuf_v1 version 4, so Mesa's EGL in the web process asks `get_surface_feedback` for its surface; the
  server's handler does nothing, no object exists for the new id. When a page leaves its web process (a cross-site
  navigation) Mesa destroys that feedback object; the request waits unsent while WebKit keeps the process (back/forward
  cache, process cache) and arrives when the process is used again: the server answers "invalid object" and cuts the
  process from cog's display, and its page can never attach a surface (`WAYLAND_DEBUG=1`: `wl_surface#8.destroy`,
  two `wl_buffer.destroy`, then `zwp_linux_dmabuf_feedback_v1#12.destroy` → `invalid object 12`). Not OSYR's cog
  patches: none of 0001-0004 touches the web process's display, and the build server and QEMU (no GPU: Mesa's
  software path asks no surface feedback) never showed it. v0.66.0 had the same library (Buildroot 2026.08.1).
- **Fix.** `board/osyr/patches/wpebackend-fdo/0001-linux-dmabuf-surface-feedback-object.patch` (applied by
  `external.mk`): `get_surface_feedback` creates the object and sends it the default feedback, as the protocol allows.
  Checked on the laptop with the patched library (built on the server for the target) loaded by a hand-run cog of the
  image: 6 rounds of other site, back, forward, two opens: 0 display errors and a frame from a web process after every
  cross-site step (without it: 27 errors, most steps with no frame); the page-driven trip below: the last page came.
  Every property of 0003 is untouched (no cog change).
- **Tests.** `tests/browser_cases.py` (the patch: one file, the function creates its object; osyr-hwtest's new step
  with the engine stubbed); `osyr-hwtest`'s `web-cross-site` on real hardware: a page at 127.0.0.1 goes to
  localhost, back, and to localhost again by itself, and the tab must show the last page with no new display error
  in the engine log; vm check `title-engine-display-kept` (no such error during `ONLY=browser-title`; QEMU likely
  never takes the path).
- **Not verified until an image is built:** the image's own build of the patch (`make wpebackend-fdo-dirclean`), the
  Google sign-in and Gmail cases, and a popup closing over its opener (a related view in the same web process: the
  same fault would cut the opener; likely the blank window of section 10).

**Changelog draft** (under `### fixes`): Fix: a browser tab could stop showing pages after going back from one site
to another (the address changed, the page stayed; Gmail and Google's sign-in were affected). The browser engine's
display now answers what the graphics driver asks for. (Needs WPEBackend-fdo rebuilt: `make wpebackend-fdo-dirclean`.)

## 13. Tabs: the one on show, two at once, a busy page (20 Dec 2026, branch `tabs-fix`)

A trial on the owner's laptop found faults in the tabs; an independent review changed the first fixes (below). Nothing
the model reads changed (tools, parameters, descriptions, result keys and texts, hints).

- **The tab on show (safety).** The person changed tab with the keyboard or the mouse and the assistant went on
  reading, filling and pressing in the tab it had opened last. Now every command reads sway's tree
  (`browser_app.sway_windows`): the current tab is the browser window that has the focus, or had it last (sway's
  `focus` lists, followed down). A tab just started keeps its place until its window is there. **Numbers** belong to
  the last read: `tabs.json` keeps the tab and the page that read was of, and a request by number (`item`, `fill`,
  `press`: follow, fill, press, download by number and their previews) on another tab or page is refused before it
  reaches the page, with the page's own answer for a number of a page that changed (`NO_SUCH_ITEM`, "The page
  changed: browser.read numbers them again."): never a fill or a press on a page the assistant has not read. read,
  find, open and tabs follow the focus.
- **Two opens at once.** Each wrote `tabs.json` as it had read it, so one tab was lost: a window that `tabs --close`
  could not close. `tabs.json` is now changed under a lock (`tabs.lock`, also taken by `osyr-web-prompt`); a new
  engine is in the list or it is ended; the lock is held until the new engine's page has come to the link (at most
  5 s), so two engines do not set up the shared profile at the same moment (the laptop logged the HSTS database
  locked). A window `falken-browser.t<N>` that is not in the list (left by an older version) is not taken in nor
  ended: the person closes it (Ctrl+W). (Taking such engines in was tried and dropped: the vault's certificate helper
  and the link trust what is in the list.)
- **Numbers of the tabs.** They stay in the order the tabs were opened, as in v0.67.0 (the sealed behaviour): a number
  given before a new tab opened next to the focused one would otherwise name another tab. Numbering as the bar shows
  them waits for the browser's own tab bar.
- **aws.amazon.com never read.** Found without the laptop: a page's own script can keep its process busy for
  seconds, and the extension answers only between the page's tasks. `pages()` gave each page 1.5 s to say hello and
  the link closed a page at the first late answer; the page linked again a few seconds later, was late again, and
  every `read` said PAGE_NOT_READY. Reproduced on the server with a page that runs its script 4.5 s at a time (every
  read PAGE_NOT_READY before; read every time after); aws.amazon.com's hello took up to 1.5 s on the server's
  16 cores. Now the link keeps a page that answered late and lets the late answer go before the next one
  (`Page.owed`, closed only past 8; a request that waits its turn past its time is not sent and owes nothing), and
  `pages()` asks all the tab's pages at once, 5 s each. The laptop's `~/.local/state/falken/browser-link.log` would
  show `ask_failed timeout` followed by `page_linked` if this was its cause; not checked there.
- **Error pages still say about:blank.** cog shows its error page with `load_alternate_html` and no base address. A
  first fix gave the reader the engine's address of the page (`webkit_web_page_get_uri`), but that is the address on
  its way, or one that failed or was stopped: a blank popup a page wrote a form into and then sent to a site that never
  answers would have said that site. Reverted; it needs the extension to tell cog's error document apart for sure
  (for instance cog marking it through a message to the page), not done.
- **The title** also drops letters drawn like a bracket, a bar or a corner (after NFKC): lone Hangul jamo, Canadian
  syllabics, Bopomofo ㄇ ㄈ ㄩ, コ, 匚 匸 冂 凵 冖 囗 丨 亅, ǀ ǁ, Tifinagh ⵎ ⵏ. Ordinary CJK, kana (but コ) and Hangul
  syllables stay.
- **Workspace 2 tabbed** (replaced by section 14). A tab that opens says `layout tabbed` again to the browser's windows on workspace 2
  (`keep_tabbed`; a window the person moved elsewhere is left alone); the same thing again changes nothing. Why it
  was once split on the laptop is not known.
- **Tests.** `tests/browser_cases.py` (`sway_tabs`, `late_answers`, the title's new cases); vm checks
  `[browser-tabs]` (also: a load to a site that never answers keeps the title's and Ctrl+L's site; the blank popup
  above never says the site on its way). All also run on the server against the image's engine with the new
  application, link and cog.

## 14. The browser's own tab bar (20 Dec 2026, branch `browser-tabbar`, phases 1 to 4)

sway's tabbed layout gave the tabs the window titles only, split by hand once on the owner's laptop, and could not
say which view is a popup. Phase 1 of the design (one window on show, a bar of our own) is built; nothing the model
reads changed (the help's text apart: see the sealed base below). An independent review of the first version found
eight points; all are fixed here (marked "review").

- **The model.** Workspace 2 shows one browser window; the others are in sway's **scratchpad** (hidden, floating,
  sized to workspace 2 first). One sway command puts a tab on show: from the scratchpad `move container to workspace
  number 2` and `floating disable`, every other tab on show `floating enable, resize ..., move scratchpad`, and
  `focus` when asked. The bar (C, `sway.c`) and the application (`browser_app.show_command`) build the same command
  from the same tree; `tests/tabbar_headless.py` compares them on made-up trees. The application uses it for `tabs
  --switch`, after `tabs --close` of the tab on show (the current one comes, without a workspace switch) and for a
  new tab. The current tab is still the browser window with sway's focus (or the last one), never one in the
  scratchpad (`__i3`). `keep_tabbed` is gone.
- **Which windows are tabs (review).** Any program that reaches the Wayland socket (the assistant's box can: a known
  limit, SECURITY-PLAN) can give its window the application id `falken-browser.t<N>` and a title like `[bank.com]`.
  So a window is tab t<N> only when its client's pid, which sway takes from the socket, is that tab's engine's: the
  application checks it against `tabs.json` (the cog it started), the bar and `--send` against cog's file for the
  bar, which names its pid (patch 0005), and they also check that the process is alive, the person's, and the
  engine's program. Any other window with that id is not a tab: not drawn, never hidden or shown, never the current
  tab. sway has **no rule** for the browser's windows any more (it moved every window with that id to workspace 2):
  the application moves its new engine's window, found by pid, to workspace 2 as soon as it is there (waited for
  10 s from the start, the list of tabs locked), with the person, and hides the tab before; a window that comes later
  (the first engine of a cold, slow computer: 30 s after the open in the vm without KVM) is placed when it comes, by
  a watcher start_tab leaves for it (detached, one at a time, its words and errors in `browser-engine.err`; or the
  browser's next command), within 120 s of the start (boot clock): never moving the person nor taking the focus
  (they may be typing elsewhere by then), in the scratchpad when sway shows another tab, else on show on workspace
  2 (the focus only if workspace 2 is in front already); a stranger window stays where it opened. A file of an
  engine that ended (a crash) is taken away by the bar (every 5 s) and by the application before it starts a tab
  of that number.
- **The bar.** `package/falken-tabbar`: a wlr-layer-shell surface (layer **bottom**, anchored top, exclusive zone,
  no keyboard), drawn with cairo and pango (pool buffers from wmenu, MIT, notice kept), only on the output of
  workspace 2 and only while workspace 2 is visible and has a browser tab. Row 1: a tab per tab, in the order they
  were opened (their numbers): a tile (a colour from the site's name and its first letter), the bar's own **marks**
  ("Popup", "blank page", "not secure": a word on a coloured pill, drawn by the bar, never text next to a page's
  words; a coloured dot on the tile when the pill does not fit), the **site** (upright, bold) and the page's title
  (italic, lighter, after a drawn dot). Every tab draws its site (review): the tab on show the whole site, the
  others its registrable end (the last two labels, three for `co.uk`-like endings), dimmed. A site is never cut at
  its end (review): it gets its room first and is cut from its start ("…" and its end, at least its last 24
  characters or its short form); the page's title is cut first, and goes when there is no room for it; when not
  even the site's end fits, the tile alone. When not every tab fits (or past 128), "+N" at the end (review). Row 2,
  off by default, the address line (Super+Shift+O, kept in `~/.config/falken/browser-bar.conf`): marks, the host
  (never cut at its end) and the path (cut first, italic). A left click shows a tab, the middle button closes it
  (sway's kill: cog closes a popup on show first, as Ctrl+W), the right button pins (14.9); a click acts on the
  window drawn where the person clicked, by its container id, after reading sway's tree again (review); a window
  that is gone is left alone. The bar is on the bottom layer so that the vault's floating window stays above it;
  full screen and the lock screen cover it. A tab moved by the person to another workspace is not a bar tab (it
  stays where they put it); `osyr browser tabs` and Ctrl+W still close it.
- **Where its words come from.** The window title (`[site] title`, cog's patch 0002, section 11) for every tab; for
  the tab on show also cog's file (patch 0005): `$XDG_RUNTIME_DIR/falken/browser-bar/t<N>` (folder 0700, file 0600,
  written to a temporary name with `O_EXCL|O_NOFOLLOW` and renamed; bytes outside printable ASCII become `?`; at
  most 4 KB) with the engine's `pid`, `view page|popup` and the **committed** address of the view on show. The bar
  checks the format, shows host[:port] and path, cuts the query to `?…`, never shows a user name or a fragment,
  shows a host too long for its room by its end (review) and "not a web address" for anything but http(s). Letters
  drawn like a bracket, a bar, a corner or a middle dot (review: U+A78F, U+02D1, U+16EB, U+30FB, U+00B7 and others)
  are one list, `package/falken-tabbar/src/lookalike.h`, the same bytes in 0002's `osyr_clean_title` (the window
  title drops them) and in the bar's cleaning; `tests/browser_cases.py` checks that both copies are the same and
  agree on every code point. All text goes through pango as plain text (no markup), UTF-8 checked, control and
  direction characters replaced, every field capped. The bar never opens, runs or follows anything it reads.
- **Keys.** `falken-tabbar --send WORD` (only `left`, `right`, `next`, `prev`, `address`, `1`..`9`) works with or
  without the bar: it reads sway's tree (the same check of which windows are tabs) and sends the same command. It
  exits 0 when it handled the word, also when sway refused a step (logged: the key does nothing more), 1 only when
  sway cannot be reached or read, 2 for another word (review). sway binds Super+Left/Right to it with `|| swaymsg
  focus left|right`, which therefore runs only when falken-tabbar cannot work; at the first and last tab, and on any
  other window, falken-tabbar moves the focus itself. Super+Shift+O sends `address`; cog's patch 0005 adds
  Ctrl+Tab, Ctrl+Shift+Tab, Ctrl+PgUp/PgDn and Alt+1..9 (9 = the last tab) and runs the same. No socket of its own.
- **Robust.** `osyr-tabbar` (sway's `exec`) starts `falken-tabbar` in the person's look; it runs the bar as a child
  and starts it again when it ends by a fault (1, 2, 4 … 30 s, not after 11 ends in 5 minutes); every IPC wait has a
  limit (3 s), a reply over 32 MB is refused, at most 6 sway commands in 3 s (a command held back is logged once
  per window), sway's tree read at most 10 times a second however fast a page changes its title (review). A bar
  that is not there loses nothing: the tabs, the keys and `osyr browser tabs` go on. Errors go to
  `~/.local/state/falken/browser-bar.err`, stepped aside to `.old` past 256 KB at any write (review), which the
  problem report collects; it never names a page.
- **The sealed base.** `tests/browser_sealed_cases.py` runs the chat's tools (each, named, choose), the help, `osyr
  doc`'s topics and 31 `osyr browser` commands with the tree before the bar (89b1f2a2) and this one, with a made-up
  sway where the windows are all on workspace 2 and then one on show and the others in the scratchpad, each with its
  engine's pid: the same bytes. Two differences are allowed on purpose (said here and in the test): `osyr doc` on
  the browser's topic, which reads the person's help (help.md), where the tab bar is now described (on 20 Dec 2026
  it still gave the same text, the new lines lying past the part `osyr doc` shows); and the shell guard's answer to
  a line naming `falken-tabs`, `falken-tabbar` or `browser_strip`, a command no training example has: its own
  refusal, "the browser's pinned and restored tabs are the user's own: they change them with the tab bar"
  (USER_ONLY), used by that rule alone. The guard's answers to its neighbours (falken-host, osyr sync, osyr-diag,
  wtype, env -u, swaymsg exec) are compared too and must not change.
- **Tests.** `make test` in `package/falken-tabbar/src` (titles, addresses, pieces, short sites, widths, words,
  lookalikes, the pid in cog's file; with ASan and UBSan); `tests/data/cog_bar_file_test.c` (patch 0005's writer,
  compiled alone with the bar's parser, with and without ASan and UBSan, run by `tests/browser_cases.py`);
  `tests/browser_cases.py` (`sway_tabs` on scratchpad trees, windows with a tab's id and another pid, the
  application placing its engine's window; the shared lookalike list); `tests/tabbar_headless.py` (the image's sway
  headless with the bar: one tab, a new tab hides the one before, keys, click, address line, popup, other
  workspaces, a hostile title, a title changed in a loop, a stranger window with a tab's id, a stale file, the next
  tab after a close, middle click, the bar started again, keys without the bar, the assistant's tab; cog's title
  code in the image's GLib); vm checks `[browser-bar]` and `[browser-tabs]`.
- **Not yet.** Drag to reorder, a tab's menu, a bar per output, the address line by click; with the real
  cog only in the image (the vm checks).

### 14.9 Pinned tabs, tabs not loaded, restore (20 Dec 2026, phase 2)

A tab costs 160 to 300 MB (a heavy one ~600 MB) on a laptop of 8 to 16 GB that also runs the 4B model: so nothing
that comes back is loaded until the person selects it.

- **The strip.** `~/.local/share/falken/browser/strip.json`, the person's (0600, folder 0700, written whole under
  another name, `fsync`ed and renamed): the bar's order of slots, pinned first. A pinned slot keeps the address its
  tab's page had **committed** when it was pinned (cog's file of patch 0005; a popup on show: the page's own; a tab
  with no http(s) address is not pinned) and its site; another slot follows its tab's committed address (never a
  popup's) and keeps its cleaned title; a slot names its tab (`t<N>`) only within the session that wrote it (a token
  in `$XDG_RUNTIME_DIR/falken/browser/strip.session`). Read as a stranger's bytes: at most 256 KB, JSON of the
  strip's shape or the file is set aside (`strip.json.damaged-1` to `-5`, the oldest replaced; also a link or a FIFO:
  never followed, never waited on) and the bar goes on with the open tabs; a file that cannot be read now (no
  descriptor left, no right) is not touched and the step fails; temporary files of writers that ended are taken away; each slot checked on its own (an http(s) address of a plain host, no
  user name or password, printable ASCII, at most 2048 bytes; a title cleaned as the bar does and cut to 120
  characters); at most 20 pinned and 128 slots; each slot has an id (12 hex). An address keeps its query (a restored
  page needs it: said in the help and SECURITY.md), never its fragment; an unpinned slot with a query keeps no title
  (the history's rule). While the history is paused no unpinned tab is kept; `history_clear` and `history_pause`
  drop the unpinned slots too (their answers unchanged). Nothing in it is run; an address in it is opened only by the
  person's click or key. The box does not see it (`.local/share/falken` is in zones' HIDDEN_DIRS); the log names no
  address or title.
- **falken-tabs** (`/usr/bin/falken-tabs`, code in the application's folder, `browser_strip.py`): `list`, `pin` and
  `unpin` (`<slot>`, `--id <id>` or `--tab <N>`), `load`, `drop` (a tab not loaded and not pinned) and `sync` (the
  bar's). The bar names a slot by its id and adds `--check` (FNV-1a of the address it drew) so that a strip changed
  meanwhile is refused; for `pin --tab` the check is of the address the tab's page has (a page that went elsewhere
  is not pinned: PAGE_CHANGED). A pin gives the person a notice naming the site; the bar draws the tab whole for 4 s
  (or until the pointer leaves it). It is
  the **person's alone**: not a capability of the application (`osyr browser`'s help, the tool schemas and every
  answer are unchanged: the sealed test), not in the help the model reads; it refuses to run with the assistant's
  marks (`OSYR_CHAT_SESSION`, `FALKEN_REQUEST`, `FALKEN_CALLER`: exit 3, USER_ONLY), and the shell guard blocks a
  line that names `falken-tabs`, `falken-tabbar` or `browser_strip` anywhere (behind `swaymsg exec`, `systemd-run`,
  `exec`, `env -u`, a glob...), and Python running the application's folder; a virtual keyboard (`wtype`, `ydotool`)
  is asked about, never allowed for good. Every step runs under the application's lock of the tabs (`tabs.lock`).
- **Tabs not loaded.** No process, not in `tabs.json`: `osyr browser tabs` and every answer of the application are
  as before (the assistant numbers the open tabs in the order they were opened; pinning does not change it). The
  bar draws them dimmed with a "not loaded" pill, the site from the stored address parsed by the address line's code
  (`tb_parse_url`), the stored title cleaned again, "not secure" for plain http; a pinned one not on show is its
  tile alone. The bar is on workspace 2 whenever there are slots, loaded or not (an empty workspace 2 with only
  tabs not loaded: a click or a number key starts one), and runs the session's first sync when it starts. A click, a key
  (`--send` left, right, next, prev, 1..9; cog's Ctrl+Tab and Alt+N run it) or `falken-tabs load` starts it with the
  application's `start_tab` (the same engine, profile and placing), under its lock, and binds it to its slot; when
  the start fails the slot stays not loaded, the error goes to the log (`browser-bar.err`) and a notice says so.
- **Pin.** A right click on a tab, Super+Shift+P (`--send pin`, the tab on show) or `falken-tabs pin`. Unpinning
  puts the slot first among the others. A pinned tab that closes is not loaded again; another that closes is
  forgotten.
- **Restore.** The bar has `falken-tabs sync` note the open tabs when their set or their addresses change (400 ms
  after; a title at most every 10 s), so a crash or a power cut loses at most that. On the first sync of a session
  every slot becomes not loaded: the pinned ones, then the 30 latest others. Without sway's tree (a session
  ending) a tab that stopped is not forgotten.
- **For the bar** falken-tabs writes a plain copy in the bar's runtime folder (`falken-browser-strip 2`, then
  `slot <id> <pin> <tab or 0> <address or -> <title>` a line); the bar checks it again (`tb_parse_strip`: any line of another shape and the
  whole copy is ignored) and orders the slots and the open tabs (`strip.c`: `tb_entries`, `tb_layout`).
- **Tests.** `tests/browser_strip_cases.py` (hostile strip files and slots, caps, the copy read back by the bar's
  parser, pin and unpin and their order, committed addresses, popups and forged files, restore after a crash, lazy
  start, failed start, a changed slot, the refusals for the assistant, the shell guard, HIDDEN);
  `package/falken-tabbar/src/test_strip.c` (the copy on hostile bytes, the order, the widths; with ASan and UBSan,
  run by `tests/browser_cases.py`); `tests/tabbar_headless.py` (restore, click and key load, Super+Shift+P, right
  click, close, failed start, hostile files); vm checks `[browser-bar]`.
- **Known limits.** A program of the person's outside the box can write the strip or the bar's copy (it could also
  run the browser): it can put an address there, never open it. An unpinned tab whose engine dies after it started
  (cog's file for the bar left behind: the bar sets it aside as `c<N>`) stays, not loaded, with its last committed
  address; nothing starts it again by itself. When the bar holds a step back (6 commands in 3 s) it looks again as
  soon as the window allows. Unloading idle tabs (opt-in) is phase 4.

### 14.10 Site icons (20 Dec 2026, phase 3)

The bar draws a site's own icon in place of its letter tile; nothing about it may let a site reach the bar's code
or the person's network.

- **What is fetched.** Only `https://<host>[:port]/favicon.ico` of a site a tab **committed** (cog's file of patch
  0005, as noted by `falken-tabs sync`), never an address a page gives (`<link rel=icon>`): not in this phase. Plain
  http sites and IPv6 addresses written as the site keep their letter tile.
- **Who fetches.** `browser_icon.py` (the application's folder), never the bar. `falken-tabs sync` starts a worker
  (detached, its own session; its environment only the session's HOME, XDG_DATA_HOME and XDG_RUNTIME_DIR, from which
  it finds its own files; no session secret, no proxy setting) for the open tabs' sites not in the cache; one worker
  at a time (`icons.lock`, its pid in `icons.worker`), at most 16 sites a run. Its files are opened without
  following a link and must be regular files of this user's. For each site the worker starts `fetch` in its own
  process group: 5 s for the network, what is left of 6 s for the decode, killed with its group at 8 s; a kill or a
  decode out of time is ours, not the site's failure (tried again). `fetch` resolves the name itself and connects to the
  address it checked (public only: no loopback, private, link-local, CGNAT, multicast, unspecified or reserved
  address, IPv4 or IPv6, v4-mapped too; a name with one such answer is refused; an address written as the site is
  allowed only when it is the site itself), with the name for TLS (SNI) and `Host`: a second DNS answer cannot move
  it (DNS rebinding). An address written as the site is allowed only for that very origin (the same address on
  another port is another site). Public means: not in a table of its own (0/8, 10/8, 100.64/10, 127/8, 169.254/16,
  172.16/12, 192.0.0/24, 192.0.2/24, 192.88.99/24, 192.168/16, 198.18/15, 198.51.100/24, 203.0.113/24, 224/4,
  240/4; ::, ::1, ::/96, 64:ff9b:1::/48, 100::/64, 2001::/23, 2001:db8::/32, 2002::/16, 3fff::/20, 5f00::/16,
  fc00::/7, fe80::/10, fec0::/10, ff00::/8), whatever Python's version says, and global; v4-mapped and NAT64
  (64:ff9b::/96) addresses as the IPv4 inside. TLS checked with the system's CAs. No cookie, no referrer, a fixed `User-Agent` ("Mozilla/5.0
  (X11; Linux x86_64) AppleWebKit (KHTML, like Gecko)"), `Accept: image/*`. At most 3 redirects, https only, each
  checked again; 5 s in all (a timer: a site sending a byte now and then is cut); at most 64 KB read, whatever
  `Content-Length` says. A `text/*` or SVG answer is refused. **With a proxy set (https_proxy, http_proxy, all_proxy,
  either case) nothing is fetched**: falken-tabs decides it in the session's environment and tells the worker (which
  has none); the fetch would go around the proxy (deviation from the plan: no proxy handling here).
- **Decoding.** `decode` runs in **bubblewrap** (`--unshare-all`: no network; only `/usr` read-only, a private
  `/tmp`, no home, no environment); without bubblewrap nothing is decoded. Pillow, only ICO, PNG, GIF, JPEG and WebP
  (`Image.open(formats=...)`; never SVG), the size read before the pixels (at most 1 megapixel; an ICO's largest entry
  within it, the one closest above 32 px chosen; `MAX_IMAGE_PIXELS` set and a decompression bomb an error), the
  first frame only, made 32x32 (fitted, transparent around) and premultiplied: exactly 4096 bytes of cairo's ARGB32
  on stdout. Each of `fetch` and `decode` limits itself: 256 MB of address space, 6 s of CPU (the wall wait; a decode costs
  about 0.12 s on a real computer, 3.3 s in the vm without KVM), 32 open files, no core
  file, no file written. On any failure nothing is written and the site is not tried again in this session
  (`icons-failed` in the runtime folder).
- **The cache.** `~/.local/share/falken/browser/icons/cache/<16 hex of HMAC-SHA-256 of the origin>` (0600, written
  whole; the box does not see `.local/share/falken`). The HMAC's key is a random secret of the cache's own
  (`.secret`, 0600, made on first use): the names cannot be tested against a list of sites. At most 500 (the oldest
  go), fetched again at most once a week. A folder named `cache` inside a hidden one: `osyr backup` leaves it out
  (its existing rule; backup.py and every text the assistant reads unchanged); `pinned-icons` is backed up with
  `strip.json`. Not `~/.cache/falken/browser`: the application takes that folder away (WebKit's old cache).
  **It follows the history**: nothing is fetched while the history is paused (a worker stops when it sees it), and
  `history_clear`/`history_pause` empty the cache with the strip's unpinned slots: a running worker is ended first
  (the process icons.worker names, checked as this user's browser_icon worker leading its own group, by its start
  time), its lock taken, the cache and its secret removed; a worker that would still write checks the secret before
  each write (a clear makes a new one) and writes nothing of before.
- **Pinned.** At pinning, the icon then in the cache for that site is copied to `pinned-icons/` (named by an HMAC
  with that store's own secret, which a history clear keeps) and never fetched again; pinning again copies again; the copy goes when no pinned slot names the site.
- **The bar.** The strip's copy (`falken-browser-strip 3`) names each slot's icon (`c` or `p` and 16 hex, or `-`).
  The bar opens it in the data folder (no link followed) and reads it only if it is a regular file of this user's of
  exactly 4096 bytes (`tb_read_icon`); anything else, the letter tile. It never decodes: the bytes go to
  `cairo_image_surface_create_for_data`. It looks again when a name changes and every 5 s (a fetch brings one later).
  The icon is drawn only when the origin drawn is the slot's: scheme, host and port (a tab that went elsewhere, to
  plain http too, or a popup on show, keeps its letter), and never replaces the site's text: only the tile. A mark
  drawn as a dot on the tile has a ring of the bar's colour around it, so it reads on any picture.
- **Tests.** `tests/browser_icon_cases.py` (a local https server with a test CA: good ICO, PNG, GIF of 200 frames,
  WebP, JPEG; an ICO and a PNG saying 65535x65535, 1.5 megapixels, a truncated WebP, SVG, BMP, 64 KB + 1 with and
  without a length, 10 MB, `text/html`, a slow drip, redirects to http, to 127.0.0.2, to a name of 10.x, to a name
  with one local answer of two, more than 3; a site that is a local name; a proxy; an unknown CA; the real processes
  with bubblewrap and their limits; the worker's cache, week, failures, pause, cap, lock and kill; the strip's
  names, the pinned copy and the history), `test_strip.c` (the 4096-byte rule: shorter, longer, empty, a link, a
  FIFO, a folder, a path), `tests/tabbar_headless.py` (a pinned tab's icon drawn, a file of another size not).
- **The guard.** A line naming `browser_icon` is refused like `falken-tabs` (the same refusal; Python running the
  application's folder keeps the rule it had).
- **Limits.** The decoder runs with the person's account inside bubblewrap's namespaces, not under a seccomp filter;
  `fetch` itself (TLS and HTTP parsing in Python) runs with only its rlimits and the empty environment. The site
  sees the laptop's address once more (outside the engine: no cookie, so it cannot tie it to an account by them).

### 14.11 A new tab by hand (21 Dec 2026)

The person had no way to open a new tab themselves: Super+O and Ctrl+L open in the current tab. Now three ways open
the same address prompt (osyr-web-prompt, wmenu in the person's look) **empty**, and what is typed opens in a **new
tab**; Esc opens nothing. Nothing the model reads changed (the sealed base: the same two deliberate differences).

- **Super+T** (sway; the key was free) runs `osyr-web-prompt --new-tab` from anywhere.
- **Ctrl+T** in a browser window: cog's patch **0006** (after 0005), in the Falken browser's windows only, from the
  platform's own key handler (the compositor's key events: a page cannot send it), starts `osyr-web-prompt
  --new-tab` with fixed words (no shell) and **without** the window's `OSYR_WEB_TAB` and `OSYR_WEB_ADDRESS`, so
  nothing of the window is offered. Ctrl+T was not one of cog's keys.
- **The "+" button** of the tab bar: drawn by the bar (a frame and a cross of two lines, not a letter), 28 px, right
  after the last tab drawn, or at the end after "+N" when the bar is crowded. Its room is kept by the layout
  (`tb_layout` takes `new_w` off the width before placing any tab), so no tab, however many or however long its
  title, covers or moves it; a tab's text is drawn inside its own tile and cannot imitate it in that place. A left
  click runs `/usr/bin/osyr-web-prompt --new-tab` (posix_spawn, fixed words); other buttons do nothing. The bar
  still takes no keyboard (layer shell, no keyboard interactivity); the prompt takes it, as for Super+O.
- **The prompt.** `--new-tab` is its only option (anything else on its command line: usage, exit 2, nothing
  opened); in that mode it ignores the window's id and address, labels itself "New tab   Open or search:", offers
  no item, and runs `osyr browser open "--target=<typed>" --new-tab --json`: the same address handling as Ctrl+L
  and Super+O (no shell; a text starting with `-` is the text, never an option). The new tab is started by the
  application under `tabs.lock`, as the assistant's `--new-tab`; the tab on show before stays open. The assistant
  cannot fill the prompt: it only ever opens empty, and it is the person who types.
- **Tests.** `make test` (the layout keeps the button's room; after the last tab, at the end when crowded);
  `tests/browser_cases.py` (the prompt's new-tab mode with a stand-in menu: empty, the new-tab open, `-` text, Esc,
  refused arguments; Super+T bound once; patch 0006's code); `tests/tabbar_headless.py` (the button drawn inside
  the bar with a 3000-letter title on another tab, a left click starts the prompt with `--new-tab`, right and
  middle clicks nothing); vm checks `[browser-bar]` `bar-plus-button-prompt-esc`, `bar-ctrl-t-new-tab`,
  `bar-super-t-prompt-esc` (the real cog, wmenu and keys).

### 14.12 Sleeping tabs (21 Dec 2026)

On the 7 GB laptop, 7 tabs and the 2 GB model filled 3.3 of 3.45 GB of zram swap: a light tab takes 160 to 300 MB,
a heavy one about 600 MB. Now, when memory runs short, the tab that has gone longest without being on show is
**put to sleep**: its engine (cog) is ended, its slot stays in the bar, dimmed and marked "asleep", with its committed
address and title, and selecting it loads it again (the slot's `load`, as a tab not loaded). One tab at a time, until
memory is no longer short. Pinned tabs can sleep too. Nothing the model reads changed (the sealed base: the same two
deliberate differences).

- **When memory is short** (`package/falken-tabbar/src/mem.c`, pure functions tested by `test_mem.c`): the bar reads
  `/proc/meminfo` and `/proc/pressure/memory` every 5 s (no root; the image's kernel has `CONFIG_PSI=y`, on by
  default; without PSI the memory figures alone decide). **Short** when PSI "some" avg10 ≥ 10 % (tasks waited for
  memory a tenth of the last 10 s), or MemAvailable < 10 % of MemTotal with no swap or less than 25 % of it free, or
  swap (≥ 256 MB) less than 10 % free with MemAvailable < 20 %. It stays short until **all** of: PSI < 5 %,
  MemAvailable ≥ 15 %, and no swap, 20 % of it free or MemAvailable ≥ 25 % (hysteresis: no sleeping and waking at
  one edge). Why these: zram makes swap cheap, so swap alone is no sign (a full swap with 20 % of memory available is
  the model's own pages, not a shortage); the laptop of the 21 December report (about 13 % available, 4 % of swap
  free) is short by the third rule; PSI is the kernel's own measure of tasks waiting, so a sudden pressure counts
  even with figures that look fine. **At most one sleep in 30 s**; none within 3 s of a tab switch, or while one of
  the bar's own steps is held back or a sleep is running; when `falken-tabs` finds no tab that may sleep it is asked
  again only after 2 minutes; a sleep that freed less than 64 MB (memory available plus swap free, 30 s later) stops
  them for 10 minutes and says so in the log. No new daemon and no busy polling: the bar's own loop, which already
  wakes every second.
- **Which tab** (`falken-tabs sleep --auto`, `browser_strip.py`, under the application's `tabs.lock`): among the open
  tabs, the one whose last moment on show is the oldest (the bar writes `$XDG_RUNTIME_DIR/falken/browser-bar/shown`,
  `falken-browser-shown 1` and `t<N> <seconds>` lines, when the tab on show changes; a tab never seen on show counts
  from its engine's start). Never: the tab on show (sway's tree; without it nothing sleeps); a tab on show in the last
  **5 minutes** (or started in them); the assistant's current tab; a window not on workspace 2 or in the scratchpad
  (the person moved it); a tab whose cog file cannot be read or names another pid (nothing is known); a tab with no
  web address to load again; while the history is paused, a tab not pinned (its slot would not be kept); and any tab
  whose cog says **keep** (below). Exit 4 when none may sleep, with the count of each reason in the log.
- **What keeps a tab awake: cog's `keep` line** (patch 0005, in the bar's file `t<N>`, only when one is true, words in
  this order): `audio`: a view of the tab plays sound (`webkit_web_view_is_playing_audio`, watched through
  `notify::is-playing-audio`); `typed`: the person pressed a key that types (a character, Ctrl+V, Backspace, Delete,
  Enter) in the view on show, from the platform's key handler (the compositor's events: a page cannot fake it), until
  that view's next committed load; `popup`: a page's window (a sign-in popup) is open; `cert`: the tab holds a yes to
  a site's request for the person's digital certificate (0004 keeps it in this process only; patch **0007** marks the
  application while that table is not empty and clears it when the vault locked). A download needs no word: OSYR's
  downloads run in their own session (`browser_download.py`), not in cog's process group, and cog has none of its
  own.
- **The sleep itself**: the engine's pid recorded in `tabs.json`, checked as this user's cog (`alive`), ended by its
  process group (`end_engine`, TERM then KILL), the tab taken out of `tabs.json`, its bar file removed, the slot
  marked `"asleep": true` (kept only while it has no tab; a load or a new session clears it). The bar's copy says it
  in the slot's flags (`1` pinned, `2` asleep, only for a tab not loaded), and the bar draws "asleep" where it drew
  "not loaded". Log line: `sleep: slot <id> (t<N>) asleep, memory short: <s> s since on show; memory available <MB> MB,
  swap free <MB> MB, pressure <x> %; kept awake: <reason> <count>, ...` (or `by hand`): never an address or a title.
- **What is lost** (everything that lived only in that cog process): the scroll position and form fields not
  sent (a tab with work not sent is kept awake: a key typed, and since the review of 0008 to 0010 also a box ticked,
  a choice made, a slider moved or text typed in any frame, a trusted `input` or `change` event the web extension
  tells cog once per document as `osyr-form-touched`, a file given to the page, a field the assistant wrote or the
  vault filled; all "typed" until the tab's next page), `sessionStorage`, a page reached by POST (a form's result
  page comes back as a GET of its address: the form is not sent again, and the page may show something else or an
  error), the back and forward history of the tab, session cookies (each tab is its own cog process with the shared
  `cookies.sqlite`: persistent cookies stay, a session cookie goes, so a site may ask to sign in again), a page's
  running scripts and connections. The certificate yes is never lost by sleep (kept awake). help.md says it plainly.
- **The person**: `falken-tabs sleep off|on|status` (remembered in `~/.config/falken/browser-sleep.conf`, read by the
  bar and by `falken-tabs`; on by default). By hand: the **right button held** on a tab (600 ms or more; a shorter one
  pins or unpins, now at the release) runs `falken-tabs sleep --tab <N>`: any open tab but the one on show, even one
  playing sound or using a certificate (the person chose it; nothing of theirs is lost), but never one whose keep
  line says `typed` or `popup` (work not sent, a page's own window): refused with a notice that says why
  (`KEPT_AWAKE`). No key: none needed. Not known to cog: a form being sent or a file being uploaded right now (WebKit
  tells nothing of a request in flight); a form sent by a key or a click ends in a new page, and the "typed" mark
  lasts until that page commits.
- **The assistant**: its list of tabs is the running engines' (`tabs.json`), so a sleeping tab is no longer a tab
  for it and the numbering ("the second tab") counts only the others. Auto never puts its current tab to sleep; if
  the person does (by hand), its current tab becomes the tab on show, and its next numbered action (item, fill,
  press) gets the existing refusal "The page changed: browser.read numbers them again." (`NO_SUCH_ITEM`): it never
  acts on a page it has not read.
- **Security**: the bar only asks; `falken-tabs` chooses and ends the engine under the application's lock, by the pid
  it recorded and verified, never by name or pattern. Its inputs are the kernel's figures and files the bar already
  checks (cog's file, the strip, the shown file: this user's regular files, never through a link, every line of its
  shape or left out). A page cannot make **another** tab sleep by its own choice: it cannot write those files or
  name a tab. It can use memory, as any program can, and so bring the next sleep closer (the oldest tab, by the
  rules, never one kept awake); the 30 s gap and the 10-minute stop after a vain sleep bound the churn. A page can
  keep **itself** awake by what a real page does: playing sound (even silence) or keeping a sign-in window open;
  accepted, since telling a real player from a fake one is not possible from outside.
- **What only a real laptop shows**: whether the thresholds sleep tabs early enough before the model slows, how much
  a sleep frees with zram (compressed pages), and whether the 5-minute and 30-second figures feel right. The bar's
  log has every decision with its figures for that.
- **Tests.** `make test` (`test_mem.c`: the readers, each rule, hysteresis, the gap, the off switch, a busy moment, a
  vain sleep, none found; `test_text.c`: the keep line, of its shape or the file not valid; `test_strip.c`: the
  flags, asleep only when not loaded); `tests/browser_strip_cases.py` (the order, every exemption, the switch, by
  hand, loading again, the assistant's list and its refused numbered action, the log's words, hostile keep lines
  and shown files, the arguments); `tests/browser_cases.py` (0005's keep code, 0007, 0005's writer read by the bar's
  parser); `tests/tabbar_headless.py` (the shown file, made-up short memory reaches falken-tabs, the right button held,
  the asleep tab loaded by a click); vm checks `[browser-bar]` `bar-sleep-default-on`, `bar-sleep-switch`,
  `bar-keep-typed`, `bar-keep-typed-ends-at-load`, `bar-sleep-by-hand`, `bar-sleep-refuses-on-show`,
  `bar-sleep-load-again` (the real cog).

## 15. Selecting, the clipboard and sending files (21 Dec 2026, branch `cog-basics`)

Three basics did not work on the owner's laptop: text could not be selected with the mouse, copy and paste with
the rest of the desktop did nothing, and a page's "choose a file" button did nothing. Each had one cause in cog
0.18.5 with WPE WebKit 2.50.5 (FDO backend); three cog patches and the web extension fix them.

- **Selection** (patch **0008**). cog makes a button 1, 2 or 3 and then compared that number with `BTN_LEFT`
  (0x110): no pointer event ever said a button was held, so WebKit never saw a drag. Now the held buttons are in
  each event's modifiers, with the keyboard's (Shift+click extends a selection). Double and triple click were
  counted by WebKit already. Found too: cog ignored where the pointer entered a window, so a window that appears
  under a pointer that has not moved (another tab) took its first click at the last motion's place; now it takes the
  enter's. Ctrl+A on a page and Ctrl+C on a page's text: WPE WebKit runs those keys only where the focus can be
  edited (`WebEditorClientWPE`); after them cog asks the web extension (`osyr-key-command`) and runs the engine's
  own Select All or Copy when the focus is not a field and the page did not take the key (preventDefault, as a web
  terminal does for Ctrl+C). Shift with the arrows selects inside fields (WebKit); on a page's text there is no
  caret to move, as in other browsers without caret browsing.
- **The clipboard** (patch **0009**). WPE's clipboard is libwpe's pasteboard, a table inside cog's process that the
  FDO backend never connects to Wayland; WebKit 2.50 pastes only plain text from it (read as Latin-1) and never an
  image or a file. cog now binds `wl_data_device_manager` on its own connection.
  *Paste*: on the person's Ctrl+V, Ctrl+Shift+V or Shift+Insert in the tab on show (the compositor's key events),
  cog reads the desktop's selection (text as UTF-8 up to 4 MiB within a second, else `image/png` up to 16 MiB within
  3 seconds, its signature checked) and sends it to the web extension as a user message; the extension gives the
  focused element a `paste` event carrying it (a DataTransfer: the text, or the picture as `pasted-image.png`, a
  File) and types the text the page did not take (`insertText`). The key does not reach the page. The extension's
  isolated world is set up in every frame of the page, of any site; the paste goes to the frame whose document has
  the focus and whose focused element is no frame (none: nothing is pasted, said in the log). One paste at a time:
  the key's repeats and a press while the last paste is on its way are dropped (reading a slow program's clipboard
  holds cog's loop up to 1 s, 3 s for a picture). The review of 20 Dec 2026 removed the earlier way for a frame of
  another site (the engine pasting Latin-1 text from the pasteboard for 2 seconds): the pasteboard never holds the
  desktop's clipboard now. It also found the tab's own copy pasted back as a C string from bytes with no nul after
  them (a read past their end): now a string of exactly their length.
  *Copy* (as changed on 21 Dec 2026, below): the pasteboard is emptied when the person presses Ctrl+C, Ctrl+X,
  Ctrl+Insert, Enter or Space, or a mouse button, in the view; what the page writes into it next (its copy, a
  button's Clipboard API `writeText` or
  `execCommand('copy')`) becomes the desktop's selection (`text/plain;charset=utf-8`, `text/plain`, `UTF8_STRING`,
  `TEXT`, `STRING`, and `text/html` when the page gave it), the pasteboard emptied again; cog serves it without
  blocking (a program that asks and never reads is given up after 10 seconds, its pipe closed) and pastes its own
  copy back without asking the compositor.
  *Not done*: a page's `navigator.clipboard.readText()` gets nothing (WPE's legacy API denies it, and the pasteboard
  is empty: a page reads the clipboard only from the person's paste); copying an image out of a page (WebKit 2.50's
  libwpe pasteboard writes no image); the paste event the extension makes is not `isTrusted` (a site that checks it
  ignores the paste: none known). The smallest WebKit changes that would remove the workarounds:
  `PlatformPasteboardLibWPE::readString` decoding UTF-8 (`String::fromUTF8` instead of the Latin-1 constructor), and
  `PasteboardLibWPE` implementing `read(PasteboardFileReader&)` and `read(PasteboardWebContentReader&)` for
  `image/png` with binary data in libwpe's pasteboard.
- **Sending files** (patch **0010**, `osyr-file-pick`). cog never answered WebKit's `run-file-chooser`. Now it
  starts `osyr-file-pick` for the tab on show, one at a time, with `--multiple` and `--accept <types>` (the page's
  MIME types when made of plain characters). The picker is a wmenu list in the person's look (`osyr-menu`): the home,
  with Downloads, Documents, Pictures/Screenshots and Pictures first, and the person's USB disks; type to filter;
  folders as `name/`, `../` back up; the page's types first (a hint, not a filter); each file confirmed with its full
  path ("Send this file to the page"); with `--multiple` chosen files are marked `* `, the others two spaces (a name
  never starts with a space, so a file named like a mark or like the send line is only that file) and "Send the N
  chosen files" ends; Esc sends nothing. Never offered: names starting with a dot (and anything under such a folder), what zones.py
  `hidden()` names, a link whose target is not offered, names with control characters. It prints the confirmed
  paths nul-ended; cog takes only absolute paths of regular files, at most 100, or cancels. The shell refuses
  `osyr-file-pick` to the assistant (USER_ONLY), named anywhere in the line (`python3 /usr/bin/osyr-file-pick`,
  `swaymsg exec`, `sh -c`, a glob).
- **A page's "copy" button** (21 Dec 2026, the owner's failure: a sign-in page's "copy code" said "copied" and
  nothing reached the desktop). Cause: cog took the page's write only within **1 second** of the button's release;
  a page busy for longer (a heavy page on the 2014 laptop) wrote it later, and it was dropped without a word
  (reproduced in the real engine: a page busy 2.5 s at the click resolved `writeText` and the clipboard kept the
  old text). Now the first write within **10 seconds** of the person's click, Enter or Space (or copy key) goes
  out; WebKit's own rule still decides whether the page may write at all (only while it handles the person's real
  input: the assistant's `press`, `element.click()` from the isolated world, is refused). After a click, Enter or
  Space: text/plain only, at most 100000 characters, and a desktop notice "Copied from <site>" (the window title's
  site; org.freedesktop.Notifications from cog, app "OSYR browser", each in the place of the last). A write
  outside that (after 10 s, or a second one) is dropped and said in the log at the next gesture. Tested in
  `tests/cog_basics_engine.py` (busy page, Enter, the limit, the notice through a stand-in service, the
  assistant's press through a stand-in link, a ClipboardItem resolving after 11 s).
- **Logs** (cog's stderr, `browser-engine.err`, fixed words): `Clipboard: text pasted into the page`, `... an image
  pasted into the page`, `... text copied from the page`, `... nothing to paste`, `... text not pasted: <why>` (too
  big, not UTF-8, not given in time), `... not pasted: no place in the page has the focus`, `... text copied from
  the page (a click|a copy key, <site>)`, `... the page's copy not taken: <why> (<site>)` (too big, not UTF-8, more
  than 100000 characters after a click), `... a copy by the page outside the person's click or copy key, not
  taken`, `... the notice could not be shown`, `Files: the picker
  opened for the page`, `Files: <N>
  chosen by the person, given to the page`, `Files: the person chose none`, `Files: the picker's answer was not
  taken`. Never clipboard content, a file name or a path.
- **Security**: docs/SECURITY.md, "The browser's clipboard, selection and file chooser".
- **Tests.** `tests/cog_basics_engine.py` (the real patched cog and web extension on a headless sway in bubblewrap,
  with a virtual pointer, wtype, wl-copy and wl-paste: drag, double and triple click, Shift+click, Ctrl+A, Ctrl+C on
  a page's text, paste in and copy out (UTF-8), a button's writeText and execCommand copy, a PNG pasted as a file, a
  page polling `readText()` while a `--sensitive` secret is on the clipboard, the tab's own copy pasted back exactly
  (its bytes followed by poisoned ones in that build), Ctrl+V held down pasting once, a frame of another site (any
  text), a box ticked and a file given keeping the tab awake, a script's
  `click()` on a file button opening nothing, one file and two through the real picker with a stand-in menu, read by
  the page and sent by its form, Esc, the logs' words); `tests/browser_cases.py` (the patches' rules, the picker with
  a stand-in menu over a made-up home: the order, hidden and dot places, links, typed paths, Back, Esc, several
  files, the types first, names that look like a mark or the send line); `tests/shellguard_cases.py`
  (osyr-file-pick refused by any road); `tests/browser_strip_cases.py` (the hand sleep refusing a tab typed into or
  with a page's window). vm checks `[browser-bar]`
  `basics-select-drag`, `basics-clipboard-in-out`, `basics-file-chooser` (the image, with WebKit's sandbox on).
- **What only a real laptop shows**: a real touchpad's drag and double tap, the person's own clipboard programs
  (foot, the vault's copy), a screenshot pasted into Telegram Web or a mail, and the picker's feel.
