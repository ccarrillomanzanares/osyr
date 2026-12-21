# OSYR: what each version brought


## v0.70.0 — 2026-12-21
### changes
- The assistant can use the other browser (Firefox) when you turn it on: in a terminal, `osyr browser engine firefox on` (`off` turns it off, `osyr browser engine` shows the state). It is off unless you turn it on, and only you can: the assistant refuses and tells you the command. With it on, reading, filling in, pressing, opening and the tabs work on the window of the two browsers you looked at last, from the assistant's next action, with the same rules as in the Falken browser (numbers only for the page just read, a question before anything is sent to an outside provider). A tool never moves to the other browser, or back, when something fails: it says what failed. The password vault does not fill in the other browser yet (it says so), private windows are not seen, and moving the focus between the two browsers with a `swaymsg` command asks you first.
- OSYR's own extension is installed into Firefox from the image, by Firefox's policy and unsigned (this Firefox accepts that), and does nothing while the setting is off. Only that program may connect it to the assistant, and only while the setting is on.
- "Open Firefox" (or Mozilla, Firefox ESR, in any case) opens the Other browser instead of searching the web for the word, and a browser's name alone is no longer a web search. `osyr app list` shows the Other browser as "Firefox" with whether it is installed, not downloaded yet or being downloaded, and whether it is running, so "is Firefox installed?" is answered truthfully. `osyr box install firefox` says OSYR already has it.
- A chat command typed where the chat asks yes or no (`/talk off`, for example) counts as a no, and then runs as the command it is; before, the assistant took it as the answer.
- The benchmark now checks "open Firefox", "is Firefox installed?", a Firefox address and that a command you declined is not tried again, in all seven languages.
- The other browser now opens without its maker's first-run welcome window. OSYR's policy turns it off, because while it is open nothing can change tabs, the assistant included. You are therefore not shown that window; its maker's terms of use and privacy notice still apply to the program and are on the maker's site, and OSYR's policy already turns off its telemetry and studies. Switching a tab does not bring that browser's window to the front, and if the browser shows another window of its own, the assistant says a new tab stayed behind.
### fixes
- The other browser's cache is now kept in its private place beside its profile. v0.69.0 left it in `~/.cache/mozilla`, where the assistant's file tools could read pages you had seen; they now refuse that folder, whoever made it. A `~/.cache/mozilla` that v0.69.0 left on your computer is not deleted: remove it yourself if you do not use Firefox in the box.
- The password vault always says why it did not fill: every refusal of your key (Super+P) shows a notice in plain words, and a Firefox window in front is refused at once, whether or not the assistant may use Firefox.
- `osyr app list` is no longer slow when the other browser is open.
- The first browser command no longer fails with "the browser's link did not start" on a slow computer: it waits for the link up to 30 seconds, and goes on as soon as the link answers.

## v0.69.0 — 2026-12-21
### changes
- Breaking (in 0.x): the Debian box is remade by itself the first time it is used after the update. The programs you installed are kept.
- Memory: when it runs out, programs are ended in a fixed order (browser tabs you are not looking at first, your session last). One tab is ended before the whole computer is in trouble; the tab stays in the bar with the notice "A page was closed to free memory".
- Browser: a new tab with Super+T, Ctrl+T or the + after the tabs. Tabs go to sleep when memory is short or by a long right press on a tab (`falken-tabs sleep on|off|status`). Text can be selected with the mouse. The browser shares the desktop's clipboard, pictures included (a page sees it only when you paste). A site's "choose a file" works, each path confirmed by you.
- The other browser: Mozilla's Firefox ESR as a second browser on Super+Shift+B, downloaded the first time you open it with its signature checked, and looked for updates every day. It comes with uBlock Origin; developer tools and DRM are off; passwords stay in the vault; the assistant does not drive it. You get a notice when its updates fail or its version is old.
- The model of this computer is loaded only when it is needed: not at all while an outside provider is chosen (AI LOADING in the top bar while it loads).
- With an outside provider that is slow, the chat says "Still waiting for" and the provider's name after 10, 45 and 120 seconds, asks once more only when nothing at all came back, and then says so and suggests `/ai local` (before: up to five silent minutes).
- When you decline sending something to an outside provider, the assistant is told the truth (the page is open, its text was not sent) and does not try again. The question appears in a small window of its own where you are looking.
- The problem report asks desktop by desktop (moving to each one), and adds a memory-by-program list, the tab bar's log and the record of programs ended for memory.
- OSYR remembers how you arranged your screens for each set of monitors and puts it back at login and when a screen is plugged in or removed (`osyr screen layout`, `osyr screen layout forget`).
- `osyr box install` knows well-known names (`firefox` installs Debian's `firefox-esr`, and says so) and lists close names when Debian has none.
### fixes
- Windows a site opens late no longer move you to another desktop; a closed tab no longer stays in the bar as a ghost.
- Call history no longer loses a line when two sides of a call end at the same moment.

## v0.68.0 — 2026-12-20
### changes
- The browser has a tab bar of its own at the top of desktop 2: every tab shows its site, its icon (or a letter) and the page's title. A long site is cut from its start, so its end, the part that says whose site it is, always shows. Click a tab to show it, middle click to close it; Ctrl+Tab, Ctrl+PgUp and Ctrl+PgDn move between tabs and Alt+1 to Alt+9 go to a tab by its place. Super+Shift+O puts an address line under the tabs and takes it away.
- Tabs can be pinned (right click on the tab, or Super+Shift+P): a pinned tab stays first, as a small tile, and comes back at your next session. The tabs that were open come back too. None of them is loaded until you choose it, so they cost no memory before. A tab whose page crashes stays in the bar, not loaded. The list of your tabs, with their addresses, is kept in your data folder; pausing or clearing the history applies to it too, pinned tabs apart.
- The site icons are fetched apart from the browser, with no cookies, from the site you are already on (not through a proxy, not for plain `http://` sites), and opened in a closed-off process with no network.
- The assistant cannot pin tabs or change the list of tabs that come back: that list is yours.
- The window title of the browser is now "[site] page title".
- Video sites: the browser has the pieces some players asked for (VP9 and AAC parsers, Opus sound).
### fixes
- The browser could name one site in its title while showing a page of another (seen as "gmail.com | Log in to Contabo"): the title now takes the site of the page really on show.
- On computers with a real graphics card, going from one site to another and back could leave the old page on screen with the new address. A fault in the engine's display part, fixed.
- A system update was undone when the computer was turned off soon after its first start, before the new version had been kept. An orderly shutdown or restart no longer counts as a failure: the new version is tried again at the next start (three starts at most).
- Several browser commands at once no longer leave a window that is no tab, and the assistant acts on the tab you are looking at; a page that changed since it was read is not filled in or clicked by number.

## v0.67.0 — 2026-12-20
### changes
- Signing in with "Continue with Google" (and other sign-in windows a site opens) works in the browser: the sign-in window shows on top in the same tab, closes by itself when it is done, and you are back on the site, signed in. Before, the Google pages replaced the site's page and the sign-in ended on a blank page. Ctrl+W, or closing the window, closes such a window and shows the page under it. A site cannot open windows you did not click for, nor more than 3 at a time; a form that sends its answers to a new window (some banks and public offices) opens it the same way. The assistant uses the sign-in window while it is up.
- The browser's window now says where you are: the title bar shows the site first and then the page's title, like "claude.ai | Sign in" ("(not secure)" after the site for a plain `http://` page), instead of "Cog". Ctrl+L shows the site and the whole address in a bar at the top and opens what you type there in that tab; Alt+Left, Alt+Right and F5 (back, forward, reload) are now in the help. What you do by hand is seen by the assistant at its next read.
- The browser shows web fonts in WOFF2 (on some sites, such as claude.ai, every icon was an empty box), AVIF pictures and JPEG XL pictures. The image is about 7.5 MB bigger.
- The browser can identify you to sites with your personal digital certificate (public administrations: tax office, social security, regional governments). Bring it in once from its `.p12` or `.pfx` file with `osyr passwords certificate import FILE` (its password is typed in the terminal and never kept); it is kept in your password vault. When a site asks for it, a window of the vault names the site and your certificate: press the letter shown to send it, Esc to send nothing. A yes counts for that site in that tab until the vault locks; a site whose own certificate this computer does not trust is never offered it. The assistant cannot import, list or send it. `osyr passwords certificate list` and `remove` manage them.
- In a conversation by voice (`/talk`), a long noise with hardly any voice in it is no longer sent to be understood, and a text where half or more of the words have letters that none of the seven languages uses is dropped, so a noise stops coming back as words nobody said. More is recorded in the log for tuning this.
- Not in the browser: video calls and the camera and microphone in pages, spell checking and reading pages aloud.
### fixes
- A site that asks for a certificate without requiring one now loads (it never did: the browser cancelled the page).
- The address bar of the browser (Ctrl+L, Super+O) no longer fails to open when the keyboard that pressed the key is gone at that moment.

## v0.66.0 — 2026-12-19
### changes
- The assistant answers in the language of your latest message (before, in the language the computer is set to). A message with no words in a language (a number, a name, "ok") keeps the language of the conversation.
### fixes
- Agenda no longer changes or deletes a different appointment when the one you asked for does not exist: it says so and lists the closest ones. An appointment is found only when all the words you said are in its title.
- A day said together with the title ("the dinner with Ana on Friday") is read as the day, not as part of the title.
- Mail search says when it stopped after the newest 3,000 mails of a folder, and which folders, instead of suggesting another date.
- The mail list says how many mails of the whole folder are unread when that differs from the ones listed. Since v0.65.0 it said ", none unread" when none of the listed mails was unread, even when an older mail in the folder was.

## v0.65.0 — 2026-12-19
### changes
- The assistant's coloured dot now means the same in the top bar and under the prompt in the chat (under the prompt it was always green). Green: the assistant runs on this computer and nothing is set up to send your conversations out. Amber: your conversations can go to an outside server, because an outside provider is the assistant or a second outside provider is set up (`osyr ai second`); the bar then says "Assistant ready (+ server)" and the line under the prompt "Assistant on this computer + server". Red: the assistant does not answer (under the prompt, also when the chat could not reach the outside provider and fell back to the model on this computer). The help explains the colours.
- The assistant can now find settings it could not before. The list of commands it reads lacked `osyr ai temperature` (how varied its answers are), `osyr audio voice language` (the language you speak), turning quiet hours of call rings off (`osyr call mailring hours off`, which is yours to type: it tells you), `osyr files index status`, `osyr a11y status`, `osyr scan list` and `osyr routine discard`, so asking for them got "OSYR cannot do that yet" or a wrong command. The list is a little longer, so the first question after the update takes longer once while the assistant reads it again.
- Diagrams: a diagram described with plain boxes such as Internet, Firewall, DMZ, Load Balancer, App Server and Database now comes out as an infrastructure diagram, with pictures for the boxes and the DMZ as a zone, without saying "infrastructure" or typing the kind of each box. The names are known in the seven languages, also in the plural.
- The website has a new results page (linked from About as "How the AI scores") with the exam of 18 Dec 2026: OSYR's own 4B model against a 35B model on a server, task by task. The download page and the README now say that starting from a USB stick can be slow: on a 2019 laptop the first answer came about 10 minutes after turning it on, and later answers took 7 to 14 seconds; other computers were not measured.
- Breaking (in 0.x): the assistant's shell commands are now fenced, and a few things that worked from them do not any more. A command without administrator rights cannot open the terminal the chat runs in (the system enforces it, not only the guard), so programs that make a terminal of their own do not run from the assistant's shell: `tmux`, `screen`, `script`, `foot`, `ssh -t`, and `swaylock` or `podman` started by hand; use the `osyr` tool for the lock and the box, or a terminal of your own. Making, removing or changing people, passwords and administrators through the shell (`useradd`, `usermod`, `passwd`, editing the account files...) is refused for good, and the assistant points to `osyr people`. `crontab` runs from the assistant's shell only in a few exact forms.
- Security: the chat's administrator shell commands leave nothing behind. When one ends, everything it left running is stopped and `sudo` forgets the password, so a program it started cannot go on using your rights or open the chat's terminal to show a fake password question. The settings `task` and `minutes` of `osyr sys sudo` therefore no longer spare the password between two administrator shell commands: each asks again (the assistant's tools that write or edit files still use the setting).
- A shell command that starts a program outside the chat's fence (`systemd-run --user`, `swaymsg exec`, `at`, a cron entry, typing keys into your windows) always asks, never offers "always", and says above the question what it does.
### fixes
- The mail account window (`/mail account`) closes when you press Enter. It used to stay open with nothing to do.
- The start screen is drawn again when the window changes size before your first message, and it reads its cards again, so a mail account saved meanwhile shows.
- Asked to fill in a PDF form, the assistant no longer writes a new document and says the form is filled: reading or finding a PDF with boxes to fill in now says to use `osyr pdf form fields` and `osyr pdf form fill`.
- The mail account questions (`/mail account`) are now in your language, in the seven languages, and accept your language's letter for yes. They were in English only.
- A document made from a note starts with the note's title.
- Documents and Notes: when a change leaves almost none of the words a part had, the assistant is told so, with how to undo it, so that it notices when it has written over the wrong part of a letter. A new document also gives it the number of each part.
- Sheets: asked for a total of only some rows (what SUMIF does elsewhere), the assistant is told how to get it with the functions the sheet has (a column of IF and a SUM), and that a total comes from a formula of the sheet, not from its own arithmetic.
- When the assistant repeats a call that failed, it is told again what the first failure said, for every kind of failure. A repeated request to open an application now tells it how to go on with that application's tools.
- Mail: a list of mails always says how many are unread, also when none is.
- Sheets: after an undo the assistant is told which cells are errors, so it does not say everything is as it was when it is not.
- Agenda: a repeating event that ends in a month ("until March") ends on that month's last day.
