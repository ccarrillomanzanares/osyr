# OSYR: what each version brought


## v0.51.0 — 2026-12-10
### changes
- Find a document by what it says, not only by its name: "the insurance PDF they sent me in summer", "la factura de la luz de octubre". `osyr files search` (and the assistant) looks in an index of your documents (Documents, Downloads, Desktop and Notes: PDF, LibreOffice, Word, Excel, PowerPoint and text) by their words and their meaning, in several languages, and shows the passage that matched. The index is built in the background only while the computer is plugged in and free, at the lowest priority; `osyr files index` shows it and pauses, resumes, rebuilds or deletes it. It stays on the computer, readable only by you; keys, passwords and hidden folders are never indexed. When no file has the words in its name, `osyr files find` now also looks in the index. The image adds a small model for meaning (about 115 MB).
- Routines: ask the assistant for something to be done again and again ("every Monday at 9, summarise the news and my week's agenda") or once ("tomorrow at 9, summarise the news"), and it does it by itself at that time. It asks first, saying when in plain words. The result goes to Notes and comes as a notice (said aloud too). A routine only reads: anything that would send, add or change something is prepared as a draft you approve later with one yes; deleting or paying is listed for you. Text the assistant reads (a mail, the news) can never create, change or approve a routine. Same AI as the chat, lowest priority, never two at once, stops after 15 minutes, skipped on battery below 30 %; a time missed while the computer was off runs once when you log in. `osyr routine add|list|last|run-now|remove|drafts|approve|discard`.
- Notes from a meeting or a call: press Super+Alt+M (or ask the assistant, which asks first) to record a meeting with the microphone; a red band and a red notice show while it records. Afterwards, in the background, OSYR writes down what was said with this computer's speech recognition (`osyr meeting status` shows how far it is), and the assistant summarises it into a note in Notes: a summary, the decisions and the action items, in the meeting's language. The action items can go into the agenda, always after a question with the exact list (`osyr meeting agenda`). The recording (about 11 MB an hour) and the transcript stay in `~/Recordings` on this computer; with a remote AI provider the transcript is sent for the summary only after a yes. A call is recorded only when you ask, after a question, and OSYR says aloud that the call is being recorded. `osyr meeting delete` deletes a recording and its transcript.
- The assistant fills in PDF forms (an application from the town hall, a tax form): it reads the form's boxes, proposes what it knows from the conversation, your memory and your contacts, asks for everything else (never guessing an ID number, an IBAN or a date other than today's), shows every value before saving and saves a new file beside the original (`<name>-filled.pdf`, the ending in your language). It never signs or sends. Flat or scanned PDFs and XFA-only forms are said plainly not to be fillable. Scripts and links that would open or send something are left out of the copy. New commands `osyr pdf form fields` and `osyr pdf form fill`.
- Why is my laptop slow? Tell the assistant ("va lento", "the fan never stops"), or run `osyr sys diagnose`: without changing anything it shows the likely causes, the most likely first (programs using the processor or the memory, a full disk, the temperature, the battery profile, failing services, the AI's own threads...), and proposes fixes (`osyr sys fix`), each asked first; the ones that can be taken back are undone with `osyr sys fix undo`. It never closes the system's own programs.
- More of OSYR speaks French, Catalan, German, Italian and Portuguese, not only Spanish and English: what conversation mode says aloud, the status line while the assistant reads and writes, the notice of an incoming call and its spoken "answer"/"hang up" words, the microphone and screen-reading messages, and the message when a task is given up. More words name an application in those languages ("organigramme", "Flussdiagramm", "Folien").
- The benchmark measures every model in all seven languages: 42 requests are also asked in French, Catalan, German, Italian and Portuguese, never used to train a model, and the report shows each language's change.
### fixes
- A question can be answered yes in every language: "oui", "ja", "sì" and "sim" now mean yes (they were taken as a no), and "non", "nein" and "não" mean no.
- Wifi: after starting or waking up, the laptop could take about 4.5 minutes to find its network. It now looks again at least every 30 seconds, and the system has the signed list of the radio rules of each country (wireless-regdb), so the wifi no longer stays on the most limited worldwide rules.

## v0.50.0 — 2026-12-09
### changes
- New command `osyr version` (and `--json`): which OSYR this is, with its commit, the build date, the system slot (A or B), the commit of the last code update if there was one, and the AI model in use. The assistant runs it without asking and always uses it to tell the version: asked "osyr version", it once answered "3.1", which it had made up.
- The system knows its OSYR version: `/etc/osyr/build-info` has `VERSION=`, and `/etc/os-release` says `NAME=OSYR`, `VERSION_ID` and `PRETTY_NAME="OSYR 0.50.0"` (it said Buildroot's version, 2026.08.1; that one is now `BUILDROOT_VERSION`). A code update (`osyr update code apply`) and its undo write them again, and so does every start of the computer, so systems updated by code only catch up too.
- When the assistant is slow to answer, it now says why and what helps: reading the instructions (first answer), re-reading the conversation because its tools changed (for example "Opening News means re-reading the conversation: it will take about 5 min"), with the time inside the sentence and the application's name in your language, or just reading. When the wait is 2 minutes or more and the conversation is long, it suggests (on the screen; the hands-free voice leaves it out, since a spoken command is not run) `/new`, which now starts a new conversation as `/clear` does. In English, Spanish, French, Catalan, German, Italian and Portuguese.
- With a remote AI provider (for example the larger model on your own server), opening an application (Notes, Mail, News...) no longer makes the assistant read the whole conversation again: its list of tools stays the same, and an application's tools come in its answer when it is opened. A day of use with the server's model had 8 such re-reads of 6 to 25 minutes. In a test of 932 conversations that model did as well this way (71 % of the tasks right, against 70 %); the model of this computer did worse (56 % against 63 %), so it keeps the earlier way. The way follows the provider in use: if the server cannot be reached and the chat falls back to the model of this computer, or after `/ai` switches provider, it changes with it.
- With a remote provider, an application named in your language ("borra la nota", "mira el correo") is recognised as one named in English, in the singular and the plural of the seven languages ("öffne das Dokument", "apri la mappa", "Wetter"), but not in phrases where the word means something else ("la carte bancaire", "ponte en contacto", "la nota del examen"): before, the server's model once answered "La nota está en la papelera" without deleting anything.

## v0.49.0 — 2026-12-09
### changes
- A new version that was not kept is now announced on the desktop, saying why, and `/update keep` (or `sudo osyr update image keep`) keeps it: at once if it is the one running, or by starting it again on trial at the next restart.
- The lock screen says what to do: "Locked", the green ring always visible, "Type your password and press Enter." in your language, and the time it was locked. It never shows notifications, names or windows. Super+Ctrl+L, the idle lock and the lock before sleeping are the same lock, and Super+R on it says aloud that it is locked and how to unlock it.
- The laptop now sleeps by itself after 30 minutes without use, on battery and plugged in (before, never). It does not sleep by itself during a call, a screen or voice recording, dictation or an update, and it always locks first. Change it with `osyr ui suspend` or ask the assistant.
- Ask the assistant to change the usual settings, or use the commands: when the screen turns off (`osyr ui screen-off`), when the laptop sleeps (`osyr ui suspend`, on battery or plugged in), what closing the lid does while plugged in (`osyr ui lid`: sleep, only lock, or nothing; on battery it always sleeps), the time zone (`osyr sys time`, `osyr sys time zones`, `osyr sys time zone`), the keyboard layout (`osyr ui keyboard`) and the bar's clock in 24 or 12 hours (`osyr ui clock`).
- Turning the automatic lock off (`osyr ui lock off`) now needs the administrator password every time, also when you ask the assistant.
- The assistant's instructions are about 30 % shorter, so it answers sooner and fits in the memory of a small model: in a test of 868 conversations with the local model at a small memory size, it did 56 % of the tasks right instead of 38 %.
### fixes
- A new version installed with `/update` was not kept when you typed your password more than 5 minutes after it started (installed without encryption): the computer went back to the previous version at the next restart without saying so. The 5 minutes now start when you log in, and the desktop must keep running for a while before the new version is kept.
- When you say yes to opening a site the assistant proposed, it does not ask again for other pages of that site in the same conversation (plain addresses only: one with a `?` is still asked about).
- News: several addresses in one request ("add elperiodico.com and lavanguardia.com") are each added; before, they were taken as one.
- Weather: a place with its region or country ("Salt, Girona") finds that place, not another one with the same name.
- Photos: "the newest photo" is the newest file; and "that photo" no longer points at one from long ago.
- Videos: a player that is slow to start (9 seconds on an older laptop) is waited for, instead of being reported as failed.
- Voice: one word that speech recognition repeated many times ("nueve nueve nueve…") is no longer taken as what you said; real repetitions ("no, no, no") are kept.
- Screen recording's sway settings had an error (`tray_output`) that sway reported at every start.

## v0.48.0 — 2026-12-09
### changes
- Breaking (in 0.x): the old `osyr web` command is removed, together with its WebDriver. There is one browser now, the Falken one: ask the assistant, or use `osyr browser open`, `osyr browser read` and `osyr browser tabs` in a terminal.
- Super+O opens an address or a search in the Falken browser, the same browser the assistant reads and acts on, where you can sign in to Google too.
- On a slow computer, voice conversation now talks without echo cancellation and does not listen while it speaks. If you had turned echo cancellation on with `osyr audio voice echo on` before this version, it is now automatic: run it again to keep it on.
- News finds a site's feed by itself: "add https://blog.example" works with any page of the site, through the feed the page names or the usual feed addresses, always on that same site (each redirect is checked). A blog's comment feeds are left out, and a site that refuses feed readers is now said so plainly.
- The assistant gives up on what keeps failing: after a few failed tries of the same kind (the same error from an application, or pages of one site that are not found) it stops, tells you what failed, and asks you. It no longer repeats what it already told you, and does not end its answers with "anything else?".
- Help: a new "Copy and paste" section (Ctrl+Shift+C and Ctrl+Shift+V in the chat and terminals, Ctrl+C and Ctrl+V in windows, the middle click, Super+V).
- `osyr audio voice echo auto` is the new default: the first `/talk` measures how fast this computer understands and speaks, and turns the echo canceller off when it is slow. `echo on` and `echo off` are kept and win over it.
### fixes
- The sound echo canceller (in voice conversation and in calls) worked at a cycle of 5 ms, too short for a slow processor, and lost pieces of sound; it now works at 40 ms, one whole block of its own.
- A call that came in while voice conversation was starting, or coming back after an earlier call, was missed: conversation now pauses for it.
- Help, the README and the documentation reviewed against the system as it is.
### known limits
- The new echo canceller cycle and the light conversation mode have been measured with the image's sound system on this build server, not yet on a slow laptop or in a real call.

## v0.47.0 — 2026-12-09
### new
- Clipboard history: OSYR keeps your last 30 text copies. Super+V picks one and puts it back on the clipboard; the assistant can find and paste an earlier copy when you ask. Copies marked as passwords are never kept. `osyr clipboard history pause|clear`.
- You can type, or speak, while the assistant is working: what you say waits in a queue and is answered next, never lost. A status line shows what it is doing ("Reading the instructions 47%, about 6 min", "Using Notes…", "In queue: 2").
- Send files to your phone: "send the lighthouse photo to my phone" shows a QR code, and the phone downloads it over your home wifi, with no cable, cloud or app. The other way round too: `osyr share receive`, and the files arrive in Downloads/phone.
- Accessibility: Super+R reads the window aloud, Super+Shift+R the selected text, Super+Escape stops. Super+Plus, Super+Minus and Super+0 zoom; Super+Ctrl+Plus and Super+Ctrl+Minus change the font size; Super+Ctrl+C switches high contrast. The assistant does the same when asked ("read this to me", "make everything bigger").
- Camera: "take a photo" takes one with the webcam, after asking every time; it goes to Pictures/Camera. The bar shows ● CAM whenever any program has the camera on.
- Zip and other archives: "unzip holiday.zip", "make a zip of my Taxes folder". It opens .zip, .tar(.gz, .xz, .zst), .7z and .rar, and makes all of them except .rar. It refuses dangerous archives (files that would land outside the folder, zip bombs) and never extracts over your files without asking.
- Printing and scanning with printers and scanners that need no driver (almost every printer since about 2015, on the network or USB): "print the report, two copies on both sides", "scan this page". Printing always asks first, with the printer, pages and sheets. A scan goes to a new PDF in Documents.
- New Weather and Maps applications: "will it rain tomorrow?", "how do I get from A to B by bike?". No account or key; your home address stays on this computer and is sent only for a route you ask from or to home.
- New Videos application: "play Casablanca", "pause", "forward two minutes", "subtitles in Spanish". Full screen, and it remembers where you stopped.
- New Contacts application: people, their numbers, emails, birthdays and groups, imported from your phone's export (vCard). Mail finds addresses by name, and the Agenda shows birthdays.
- Passwords: a vault with one master password (`osyr passwords unlock`). The assistant can list your sites, make a strong password and save it, and fill a sign-in page; Super+P fills the page you are on, after you press the letter shown in the vault's window. The assistant never sees a password; showing or copying one is done by you in a terminal.
- Screen recording: "record the screen" (the whole screen, a window or an area, with sound and, if you say so, your microphone) to a video in Videos. A red band shows while it records; Super+Alt+R stops.
- Calls over the internet with a SIP account (free between SIP accounts; to phones with a provider that has credit): "call Ana", Super+Alt+A answers, Super+Alt+H hangs up, also with the screen locked. In voice conversation, "contesta" or "cuelga" answers or refuses a ringing call.
- Translation with no Internet: "translate this into English", the page in the browser, or a whole file, to and from English, Spanish, Catalan, French, German, Italian and Portuguese. Each pair of languages needs a model of about 37 MB, downloaded once after asking; then nothing you translate leaves the computer.
### fixes
- With your own AI server, the first answer after a restart no longer takes minutes in silence: the instructions are read ahead, and the assistant says how long the first answer will take.
- Voice conversation no longer drops what you said while the server was busy; it pauses during a call and comes back after it, and waits while the screen is being read aloud.
- The sound echo canceller no longer crackles ("tick, tick").
- When a system update fails or falls back to file-by-file, the reason goes to the problem report.
### known limits
- Translation needs a processor with AVX2, like the local AI. Without it the command says so before downloading anything.
- Passwords: a site that sends your password back in a page, in any form, can make it reach the assistant. It is marked so the assistant does not repeat it, but that cannot be guaranteed.
- Encrypted .7z and .rar archives cannot be opened yet (zip files with a password can). A .rar cannot be made.
- The browser cannot use the camera or the microphone, so video calls in web pages do not work; calls go through SIP.
- Printers and scanners that need a maker's driver are not supported.
- Calls, printing, scanning, the camera and screen recording have not yet been tried on real hardware, only with stand-ins in the tests.

## v0.46.0 — 2026-12-08
### changes
- The microphone adjusts itself: when your voice comes in too loud (clipped) it lowers its sensitivity, and raises it again if you are too quiet; it tells you once. `osyr audio mic check` listens for 5 seconds and says whether it hears you well; `osyr audio mic level low|medium|high` sets it yourself.
- Choose the assistant's voice: `osyr audio voice engine natural` (Piper) or `fast`. By default OSYR measures this computer and uses the fast voice where the natural one takes too long, and says so.
- `osyr audio voice interrupt on|off` and `osyr audio voice echo on|off` for voice conversation.
- Photo captions in colour ("en rojo debajo del icono"), and crops by naming the area ("la parte de arriba a la derecha"); a crop that names a thing in the picture is not guessed: the assistant asks where it is.
- A PDF is shown as its pages, not as text.
- Leaving the assistant in the first window offers to open it again (Enter) instead of leaving a bare terminal.
### fixes
- Voice conversation no longer cuts its own voice when the laptop's speaker is close to its microphone: if its echo is loud it stops being interruptible for that conversation and says so.
- Voice conversation no longer takes a minute to understand a sentence on slow computers (no language guessing there), and gives up with a message instead of waiting forever.
- Sound no longer stutters while speech is being understood: sound has priority over recognition.
- Push to talk (Super+Space) and /voice understand you much sooner: the speech model stays loaded for a few minutes and starts loading as soon as you press the key; presses made while it is still understanding the last one wait their turn instead of slowing each other down, and messages said while the assistant is busy are joined in order. It always uses your language.
- Pressing Ctrl+C after the assistant has already done something keeps what it did, so the next request still knows about it; Ctrl+C never closes the assistant with an error.
- A crop or blur that named something in the picture cut the middle of the photo instead; the assistant now says when the result is not what was asked.
- Diagrams: class diagrams written with the members on one line, and C4 diagrams written as "[Name]: description", are drawn properly; the assistant no longer says a new diagram, sheet or presentation is on the screen before showing it.
- A sheet's chart asked for in a presentation is drawn as a picture, and goes into a new presentation unless one is named, instead of into the last one used.
- Bold text in the assistant's answers shows as bold instead of with stars; code is left as written. Hacker News no longer fills the Technology and AI section with stories that are not about technology.
- Tests no longer leave programs running behind them.
