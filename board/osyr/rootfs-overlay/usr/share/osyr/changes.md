# OSYR: what each version brought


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
