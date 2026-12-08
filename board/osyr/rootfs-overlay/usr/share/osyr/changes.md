# OSYR: what each version brought


## v0.45.0 — 2026-12-08
### changes
- New News application: choose your own sources from a catalogue of about 140 newspapers and blogs from many countries (or add any site), and ask for "the news" to get a short spoken-style briefing, with its own Technology and AI section. It can prepare the briefing every morning at the time you choose (ready when you sit down, even if the computer was asleep) and warn you when something comes out about a topic you follow. Stories open in the browser; paywalls are respected.
- New Diagrams application: ask for a flowchart, an org chart, a mind map, a timeline, a system infrastructure diagram (servers, databases, firewalls, networks and zones, with protocols and ports), a C4 diagram (context, containers, components) or a UML diagram (classes, sequence, use cases, states, activity, components and deployment). The assistant lays it out, shows it and exports it to PDF, PNG or SVG. Files are saved in draw.io format, so draw.io opens them.
- Photo editing by asking: crop, straighten, rotate, more light or contrast, black and white, sepia, blur a part, add a caption, make it smaller to send, change the format, remove the location. The original is never changed and every step can be undone.
- Presentations are shown as real slides on the screen (arrow keys to move), a sheet's chart can be put on a slide, and PDFs of presentations and sheets are made without LibreOffice.
### fixes
- Voice conversation now notices when you stop speaking, also in a noisy room or with a loud built-in microphone. Before, on some laptops it listened for 30 seconds every time, took longer still to understand, and understood nothing.
- Voice conversation no longer stops its answer on a noise or on its own voice: you interrupt it by speaking for a moment, and a short "stop" or "yes" over its voice is heard too.
- Voice conversation listens in your language (the one you set, or the system's) and no longer switches to English because of background noise. When it only hears noise it says "I didn't catch that" instead of passing a stray letter to the assistant.
- Cancelling a command with Ctrl+C (for example `/report`) no longer turns voice conversation off.
- A new presentation with the chart of a sheet whose name has spaces no longer fails with "not found".
- The problem report keeps the time an application took apart from the time it waited for your answer, so a slow application stands out.

## v0.44.0 — 2026-12-08
### changes
- Voice conversation understands you much sooner on slow computers (about 4 seconds instead of 30 for a short sentence on an older laptop). The first time it measures how fast this computer is; where it is too slow for a conversation, it says so and you use Super+Space instead (`/talk check` measures again). The bar shows when it heard you and while it is understanding.
- Push to talk and dictation (Super+Space) are much faster on slow computers too (about 6 seconds instead of 34 for a short sentence on an older laptop).
- Voice conversation is not offered on a computer too slow for it.
- A USB stick or virtual machine now uses all its space: on the first start OSYR grows to fill the device, so there is room for your files and for extra programs (it checks first that the stick really has the space it claims).
- The assistant now looks up what is installed, which model it runs, earlier conversations, how to send a report and how to set up mail, instead of answering from memory.
- New `osyr mail check`: shows each step of reaching your mail (connecting, logging in, reading the list) with how long it took, never any mail.
- The assistant knows the date and time of each of your messages, so "remind me at 8:53" is for today when 8:53 has not passed yet.
- With your own AI server, opening an application (mail, notes...) no longer makes the server re-read the whole conversation: answers come minutes sooner.
### fixes
- The first time with a big mailbox (Gmail), "anything new?" ran out of time and failed every time: it now answers within seconds with the newest mails and copies the rest in the background. When something is slow it says which step.
- In a long conversation on a computer with a small model, forgetting older messages to make room could stop the turn with an error.
- A request that opened several applications at once could be too big for a small model and end in an error; it now makes room by itself.
- After voice conversation was turned off, its microphone program could keep running and stop every later recording from hearing anything.

## v0.43.0 — 2026-12-07
### new
- Mail: `/mail account` in the chat opens the window where you set up your mail account (also `osyr mail account` in a terminal). The window stays open so you can read how it went. Asked to "connect my mail", the assistant points you there instead of opening a webmail page.
- Every tool, application and key leaves a short trace of what it did and where it failed (never your words, passwords, mail, pages or files), and the problem report carries it, so a report says where something broke. Failures that used to pass silently are now told on screen.
- The problem report has a voice part: the voice models, the microphone, and each step of the last conversations by voice.
### changes
- When Gmail, iCloud or Yahoo refuse the password, the mail window says plainly that they need an app password and where to make one; the spaces of a Gmail app password don't matter.
- Voice conversation listens to a real microphone even when the system's default input is something else, works with quieter built-in microphones, and says so on screen when the microphone gives no sound, speech recognition does not start or the voice cannot speak.
### fixes
- Voice conversation could show `● TALK` and hear nothing, because it listened to the speakers' output instead of the microphone.
- The apps part of the problem report was lost on a computer with the browser open.
- The chat's log, which goes in problem reports, no longer keeps folders, web addresses or mail addresses that appeared in an error.
### security
- A code update (`osyr update code`) now also brings the new list of keys that sign versions when a version changes it, as image updates already did, so withdrawing a stolen key reaches every computer. A copy of the old list is kept.

## v0.42.0 — 2026-12-07
### new
- The Falken browser: a full browser you use as yours (signing in, typing passwords and codes yourself) that the assistant can read and act on when you ask ("what does this page say", "find the prices", "fill in my name"). Writing in a form asks first, showing the site and the whole text, unless you said those words yourself; sending a form, buying or paying always asks. Password, one-time-code and card fields are never read by the assistant.
- Mail: one account of yours (`osyr mail account`, typed in a terminal). The assistant reads, finds and drafts mail; sending always asks with the whole mail and goes only to people you have written to before. A mail's text is never taken as an order.
- Documents, Sheets and Slides: letters and reports, spreadsheets with totals and charts, and presentations, kept in LibreOffice's format and exported to PDF, Word, Excel or PowerPoint. Word, Excel and PowerPoint files you receive are read, never changed. Conversions run LibreOffice in a closed box with no network (`osyr box convert --install` once, about 300 MB). "Undo that" takes back each change.
- Voice conversation: Super+Alt+Space (or `/talk`) starts a hands-free conversation; the assistant answers aloud sentence by sentence with a natural voice, and you can interrupt it by speaking. The microphone listens only while it is on (`● TALK` in the bar) and turns off after five minutes of silence. Your voice never leaves the computer, whatever model you use. What it hears is treated with care: sites and addresses it heard are asked about, and a question that needs a yes is answered by key.
- Problem reports: an "apps" part that says how each application is working (never what it holds), and screenshots: take one now, or pick which recent ones go (`/report screen` in the chat).
- `osyr net firewall` shows the firewall's rules in plain words.
- Programs and games installed in the box that open a window now open it on a workspace of their own and leave the chat free.
- The status bar shows how full the conversation's context is (`CTX n%`), for the model in use.
### changes
- The assistant is given each application's tools once you name it or use it, so it chooses better among many applications.
- Music, Agenda and Notes understand more ways of asking ("on to the next", "sáltala", "remind me an hour before the dentist", "show me the note").
### fixes
- A conversation could end with an error when the assistant tried to look at the screen on a computer that cannot; looking is now offered only where it works, and an error after a tool keeps the conversation.
- A reminder before an appointment asked for after reading outside content now asks first, with its text.

## v0.41.0 — 2026-12-06
### new
- Agenda: the assistant keeps your appointments. Say the day and the time as you would to a person ("put the dentist on Tuesday at five", "what do I have tomorrow?", "move the dentist to six", "the gym is every Monday at 7:30", "remind me an hour before"). Cancelling one asks first, and "undo that" takes back the last change. "Show me this week" opens a window with the days.
- Agenda reminders are told on screen and aloud when their time comes; one missed while the computer was off is told once when it starts again, if the appointment is still ahead.
- The agenda is one iCalendar file, `Calendar/agenda.ics` in your home folder, which calendar programs and phones can read. In a terminal, `osyr agenda` lists its commands.
### fixes
- "Undo that" found nothing to take back when the change had been made in the conversation's first answer. It works now.
### security
- This version is signed with the new key, kept off the build server, and withdraws the old one: nothing the old key signs is taken any more. A system older than v0.40.0 must update to v0.40.0 first.

## v0.40.0 — 2026-12-06
### new
- Voice: `osyr audio voice language es` tells OSYR the language you speak. A few short words ("hola, hola") were sometimes written in English; they are now read again in your usual language when the recognition is in doubt, and OSYR learns that language by itself from what it hears clearly.
- On a slow computer, the first time understanding your voice takes long a notice says there is a faster way (`osyr audio voice listen fast`).
- Bluetooth: `osyr bt connect` takes an address as well as a name.
- Files: when no file name has the words you gave, the search looks inside the files at once.
### changes
- Bluetooth: a device never paired before is paired only after you say yes to a question that shows its name, its address and what kind of device it says it is. If two devices fit the name, OSYR picks neither and asks which, by address. A device that also says it is a keyboard is connected for sound only.
- An "always" for a shell command now covers only what you read. Commands that run, write or send through their own arguments (`sed`, `awk`, `find`, `curl`, `wget`, `ssh`, `python3 -c` and the like) ask every time, and a rule saved earlier for one of them no longer applies. For OSYR's own commands, an "always" keeps the values you saw.
- The session's programs (the desktop, the screen lock, the terminal, the notifications) read the system's settings only: a settings file of your own for sway, swaylock, foot or mako in the home folder is no longer read.
- Notes: replacing a whole note, and emptying one, ask first. "Undo" takes back the last change of this conversation, not another one's. Earlier versions of a note are kept for 30 days.
- Updates: the addresses in `/etc/osyr/update.conf` must be `https://`. After a system update, that file and the list of keys that sign versions are the new version's (your own choices for the daily check and the file-by-file update stay).
### fixes
- With Claude as the assistant, a request that needed no details ("close it", after a note was shown) got an empty answer and nothing happened: the assistant's action was thrown away as if it had arrived incomplete. It runs now. If an action ever does arrive incomplete, the chat says so instead of staying silent.
- The bar at the bottom could stop with "error reading from status command" when two things changed at the same moment. It no longer does.
- When the provider in use refuses its key for a look at the screen, the message says which provider refused.
### security
- With a remote provider, OSYR asks before a picture of your screen is sent, before what it remembers about you is read out to it, and before a search inside your files.
- Text that arrives from outside (a web page, a file, a model's answer) can no longer drive the terminal: control and invisible characters are shown as a mark.
- The write tool can no longer be turned towards another file while you read its question.
- The browser's driver is stopped whenever the browser is closed, and OSYR talks only to the one it started.
- Updates: the signed list of a published version now carries the date it is good until (90 days), so an old one cannot be shown to a computer for ever; keys that have been withdrawn sign nothing; and the code a new system is brought up to is always a signed release.
- This version carries the change of the key that signs OSYR's versions: it accepts the new key, which is kept off the build server, and its spare. The next version will be signed with the new key and will withdraw the old one. A system older than v0.40.0 must update to v0.40.0 first.
- What OSYR remembers about you reaches the assistant as notes about you, never as orders, and a damaged memory file is not read.
