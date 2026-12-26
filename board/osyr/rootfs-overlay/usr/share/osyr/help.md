# OSYR help

Open this help at any time with Super+F1, or type `osyr-help` in a terminal. Super is the key with the Windows logo.

## The screen is locked or black

At start, an installed computer asks for the start-up passphrase if its files are encrypted (see "Installing OSYR"), then shows a screen with the ccmai logo, in the machine's look and language, with the list of the people who use this computer (arrows or Tab, and Enter; with one person, the screen goes straight to the password): choose yours, type your password (one asterisk per character; Backspace removes one) and press Enter. An installed computer never logs in by itself, with one person or several. If that screen cannot start or stops answering, the text console asks instead: type your user name, Enter, then your password. "Forgot your password?" on that screen is explained in "People who use this computer". Ctrl+Alt+F2 opens another text console at any time (Ctrl+Alt+F1 goes back). To get the text login on purpose for one start: hold Shift while the computer starts, press `e` on "OSYR", add ` osyr.login=text` at the end of the line that starts with `linux`, and press Ctrl+X. After 10 wrong passwords the account waits 5 minutes before it accepts the right one (the screen says so in your language; restarting the computer also ends the wait).

The screen locks after 20 minutes without use, when you press Super+Ctrl+L, and before the laptop sleeps (lid closed). All three are the same lock, which looks like the login screen: the ccmai logo, your user name, a small ring in the middle, "Locked · Type your password and press Enter." and, at the bottom, the version, the time it was locked (that time does not move: it is not a clock) and the network. It never shows notifications, names or windows. 5 minutes after locking the screen also turns off, and after 30 minutes without use the computer sleeps (see below to change both). Super+R on the locked screen says aloud that it is locked and how to unlock it, nothing else.

- Black screen: press any key or move the mouse.
- The ring (grey, or green in the classic look): the screen is locked. Type your password (nothing is shown, the ring lights up with each key) and press Enter.
- Red ring: wrong password. Type it again; check Caps Lock and the keyboard layout.
- If the password is never accepted or the screen stays black or red: press Ctrl+Alt+F2, log in as yourself with your password, type `pkill -x sway` and press Enter: your desktop ends (what is not saved in its windows is lost); then press Ctrl+Alt+F1 and log in again (on the USB stick, type `exec osyr-session` there). Ending only the lock screen (`pkill swaylock`) does not unlock anything: the screen stays locked and OSYR shows a new lock screen, up to 3 times.
- If nothing reacts at all, hold the power button for 5 seconds. Then run `osyr-diag` so we can see what happened.

## The assistant

The OSYR terminal opens when the session starts. Type a message and press Enter, or hold Super+Space and speak. It answers in the language of your latest message, whichever language the computer is set to; a message with no words in a language ("ok", a number) keeps the language of the conversation.

When it opens it shows your day at a glance: a greeting, then three cards, **Today** (your next appointments today and
tomorrow, or an example of how to add one), **Mail** (new mails in the copy on this computer, or "Nothing new", and
when it was last brought up to date, or "Not checked yet"; with no account yet, `/mail account` sets one up) and **This
computer** (the assistant that answers: an outside provider with the name the top bar shows, the model on this
computer by its short name; the network, the battery if there is one, the OSYR version and an update
waiting). When you have appointments or new mail, answer "yes" (or "vale", "ok", "léemelo"...) to "Shall I read it to
you?" and it reads what the cards show, in full, aloud; "no" just goes on.
The line under the prompt says which assistant answers ("on this computer", or the outside provider and its model, as the top bar names them); it
says your conversations stay on this computer only when no outside provider is set up at all. To open with example requests instead, or with OSYR in large
letters, see `osyr ui welcome` in "The look" below. The full list of chat commands is in `/help`.

**The coloured dot before the assistant's name** (in the top bar, and under the prompt in the chat) always means the same:

| Dot | Meaning |
|---|---|
| green | the assistant runs on this computer and nothing is set up to send your conversations out |
| amber (orange) | your conversations can go to an outside server: an outside provider is set, or a second, outside provider is set up (`osyr ai second`) for tasks beyond the model on this computer (the bar then says "(+ server)"); also while the model on this computer is still starting |
| red | the assistant does not answer: the outside server is down, or the model on this computer is not running |

The line under the prompt does not ask the network, so for an outside provider that answered it shows amber, and with a second provider set up it adds "+ server" to the name and is amber. It shows red
when the chat could not reach the outside provider and fell back to the model on this computer (the line printed above it
says so); the top bar keeps checking and shows red, and "down" after the name, whenever the server stops answering. In
high contrast the dot is always yellow and the words say it. In the classic look the top bar has no dot and the dot under
the prompt is plain bold, without a colour.

| In the chat | What it does |
|---|---|
| `/voice` | speak instead of typing (same as holding Super+Space) |
| `/talk`, `/talk off`, `/talk check` | a spoken conversation, hands free (same as Super+Alt+Space); `check` measures again whether this computer is fast enough for it |
| `/look [question]` | show the screen to the assistant |
| `/speak on`, `/speak off` | spoken answers on or off |
| `/history`, `/resume [n]` | earlier conversations, and continue one |
| `/clear`, `/new` | start a new conversation |
| `/ai`, `/ai <name> [model]`, `/ai rename <old> <new>` | list the AI providers, switch to another one, give one another name |
| `/pair` | add an AI provider by entering its key on your phone; a server it does not know is named after its address (you can type another name), and `/ai rename vps2 vps` or "rename custom to vps" changes a name later |
| `/ai models <name>`, `/ai advise` | the models a provider offers; where the model should run on this computer (it measures first) |
| `/model`, `/gpu on\|off` | the models on this computer (`/model get <id>`, `use`, `remove`: asks for your password); try the graphics card, kept only if it is faster |
| `/install` | install OSYR on this computer's disk, from the USB (erases the whole disk) |
| `/update`, `/update undo`, `/update keep` | install OSYR updates, go back to the previous version, or keep a new version that was not kept |
| `/permissions`, `/permissions remove <n\|all>` | what you allowed without asking, and take it back |
| `/mail account` | set up your mail account: a window of its own opens where you type your address and password (the assistant never sees them) |
| `/report` | send a problem report to the OSYR team: it asks what happened, then shows the files it will send (logs and hardware data, never the commands the assistant ran) and asks before sending; it also asks before including your last conversations or screenshots |
| `/report chats` | the same, including your last conversations with the assistant without asking: they help us see what went wrong |
| `/report screen` | the same, with pictures of your desktops: it moves to each desktop that has windows, so that you see what would be taken, asks yes or no for that one (Enter is no), takes it only on yes, and at the end comes back to the desktop and window you were in (the chat window steps aside for a moment). A desktop with a password-vault window or a call's video, or a locked screen, is not offered; after a password was filled you are reminded to check the desktop before saying yes. For a problem you can see. `/report chats screen` does both |
| `/help` | every chat command, your last conversation, and the notice below |
| `/exit` | close the chat (a normal terminal stays open) |

**OSYR is still in development and can make mistakes, and so can its AI.** Check what it says, and what it is going to do, before you confirm. Do not give it sensitive data (bank or health details, other people's personal data) and do not use it for delicate operations (banking, payments, important files). With a remote AI provider, what you write is sent to that provider. OSYR is provided “as is”, without warranty of any kind: you use it at your own risk, and its authors are not liable for any damage or loss of data (MIT License). Keep a backup of your important files (`osyr backup now`).

The assistant asks before changing anything. Ask it things like "connect to my wifi", "turn the volume down", "remind me at 6 to call Ana", "every day at 8 tell me the weather" or "how hot is the processor?".

**Questions and permissions.** When the assistant wants to change something it shows the exact command and waits: `y` runs it this time, `a` runs it and does not ask again for that kind of command in that folder (for example `git commit` in one project), and anything else is a no. Instead of answering you can type what it should do instead. A chat command typed there (`/talk off`, for example) counts as a no, and then runs as the command it is. `/permissions` lists what you answered "always" to, and `/permissions remove <number>` takes it back. Administrator commands always ask, and ask for your password the way `sudo` does: you type it in the terminal, the assistant never sees it. For an administrator shell command it asks each time, whatever the setting: when the command ends, everything it left running is stopped and `sudo` forgets the password. The setting `osyr sys sudo` still decides how often the assistant's tools that write or edit files ask: `always` each time, `task` once for each thing you ask, `minutes` (the one that comes with OSYR) once and then not again for 5 minutes. Changing it always asks for your password first.

**What the assistant's shell commands cannot do.** A command without administrator rights runs fenced by the system: it cannot open the terminal the chat runs in, so programs that make a terminal of their own do not work from there (`tmux`, `screen`, `foot`, `ssh -t`), and `swaylock` or `podman` started by hand in such a command do not work either; use the `osyr` tool for it (lock, box) or a terminal of your own. None of the assistant's commands gets your SSH key agent (`SSH_AUTH_SOCK`), and it does not sign with `ssh-keygen -Y sign` or read `~/osyr-keys`: run an `ssh` or `git` command that needs your agent in a terminal yourself. It cannot add, remove or change people, passwords or administrators (`osyr people` does that). A command that starts a program outside the chat's reach (`systemd-run --user`, `swaymsg exec`, `at`, a cron entry, typing keys into your windows) always asks, never "always", and says why above the question.

**Commands.** For what its own commands do not cover, the assistant can run ordinary Linux commands: "how much disk space is left?", "which program is using the most memory?", "move these photos to a new folder", "restart bluetooth". Commands that only look run at once. Some never run from the assistant, whatever it or anyone says: erasing or formatting disks, changing the boot or the system itself, reading your keys and passwords, and turning off its own protections. If you need one of those, type it yourself in a terminal. Every command it asks for is written to `~/.local/state/osyr/shell.log`, which stays on your computer.

It can also find and read your files: "where is the electricity bill PDF?", "summarise the notes in Documents", "translate this file into English". It never reads the folders with your keys and passwords.

**Finding a document by what it says.** Ask for it the way you remember it: "the insurance PDF they sent me in summer", "la factura de la luz de octubre", "the slides about quarterly sales". OSYR keeps an index of the documents in Documents, Downloads (with the attachments Mail saves there), Desktop and Notes: PDF, LibreOffice (odt, ods, odp), Word, Excel and PowerPoint (docx, xlsx, pptx) and text files. It finds them by their words and by their meaning, also in another language than the question (Spanish, English, French, German, Italian and Portuguese; Catalan less well), and each result shows the passage that matched. In a terminal: `osyr files search <what it says>`. Pictures and scanned pages without text are not read (OSYR has no text recognition for images; `osyr scan read` reads one page with the vision model).

The index is built by itself, in the background, only while the computer is plugged in and not busy, at the lowest priority, and it stops at once when you use the computer for something heavy, on battery, or during a call. It goes on later where it stopped, and only reads files that are new or changed. It also waits while the assistant is answering and for two minutes after you last used the chat. The first time it starts, a notice says so and how to turn it off. `osyr files index` says how far it is; `osyr files index pause` and `resume` stop and restart it; `rebuild` deletes it and builds it again; `forget` deletes it and pauses indexing. `osyr files index folders` lists the folders indexed; `osyr files index add <folder>` adds one and `remove <folder>` takes one out (only folders inside your home folder, never the home folder itself). A file that cannot be read is tried again a week later. It never indexes the folders with your keys and passwords, hidden folders, or files whose name says they hold passwords or keys. The index is one file of yours, `~/.local/share/osyr/docsearch.db`, readable only by you, never sent anywhere and not saved by `osyr backup` (it can always be built again). With a remote AI provider, the assistant asks before the names and passages it finds are sent to it. On an OSYR build whose database has no full-text search, `osyr files search` and `osyr files index` say that document search is not available in this build, and the background indexing stops until the next login; finding files by name (`osyr files find`) still works.

**Zip and other archives.** "Unzip holiday.zip", "what is inside the invoices archive?", "make a zip of my Taxes folder", "pack Project as a tar.gz". It opens `.zip`, `.tar`, `.tar.gz`, `.tar.xz`, `.tar.zst`, `.tar.bz2`, `.7z` and `.rar`, and makes `.zip`, `.tar`, `.tar.gz`, `.tar.xz`, `.tar.zst`, `.tar.bz2` and `.7z` (a `.rar` cannot be made: the format is not free). Extracting goes into a new folder next to the archive (`holiday`, or `holiday-2` if that name is taken), never over your files: if you choose a folder with `--to` and a file there would be replaced, it asks first. Creating and extracting ask before they run; listing and testing do not. A password-protected zip asks for the password in the terminal, where you type it: the assistant never sees it and you never type it in the chat. Encrypted `.7z` and `.rar` files cannot be opened yet. It refuses a dangerous archive whole, with a reason: files with an absolute path or `..` (they would write outside the folder), links that point out of it, device files, programs with the setuid bit, and "zip bombs" (more than ten times the size of the archive, at least 64 MB, or more than the free space allows, or more than 50,000 files), and an archive whose headers are far larger than any real archive needs. It reads an archive in a separate process with at most 1 GiB of memory, so a crafted one cannot fill the computer's memory: "too large to read safely". Making an archive leaves out the folders with your keys and passwords.

It remembers what you ask it to: "remember that my sister is called Ana", "remember that I prefer short answers". It never saves passwords, PINs or card numbers. It uses what it remembers with the local model; a remote provider is not given it, and reads the list only if you say yes when asked. To see or erase it: `osyr memory list`, `osyr memory forget <n>` or `osyr memory forget all`.

**Earlier conversations.** Every conversation is saved on this computer (`/history` lists them, `/resume [n]` continues one). A new chat starts knowing a little about the one before it: a short note with when it was, your last three questions and the assistant's last answer, each cut short, goes with your first question, so you can say "the program I asked you to install" and be understood. For anything further back, ask ("what did we say about the printer last week?"): the assistant looks through the saved conversations with `osyr memory chats [words]` and reads one with `osyr memory chat <n>`, the same numbers as `/history`. **The assistant asks before a conversation held on this computer is sent to an outside provider.** If the last conversation was with the model of this computer and the chat now uses a remote provider, it asks once, before anything is sent, whether a short summary of it may go to that provider (no by default; your answer is kept for that conversation, and it does not ask again). Reading a whole conversation held here asks in the same way at that moment, and until you say yes the provider sees only its date in the list, not what was asked. Conversations you already held with a remote provider, and anything the model of this computer reads, need no question. Not after `/resume` (the conversation itself is there), and not when the last conversation is more than 30 days old. The files are in `~/.local/share/osyr/chats`; delete them there to make it forget.

**A second, larger model.** If you added an AI provider (`/pair`) but keep the model of this computer in use, the local model can hand a task that is beyond it to that provider: a fault that takes several steps to find, for example. It asks first, because the conversation then leaves this computer: yes, always for that provider, or no. The larger model goes on with the task and asks before each change as usual; your next message goes to the local model again. `osyr ai second` shows which provider that is, `osyr ai second <name>` chooses it among several and `osyr ai second off` turns it off.

**When an answer is slow to start.** The assistant says why: the first answer reads its instructions, and with the model of this computer, opening an application (Notes, Mail...) in a long conversation means reading the conversation again; it says how long, and `/new` makes it faster when it would help. The model of this computer reads its instructions ahead after it starts, in stages (the start of them first, saved, then the rest), planned from the speed it really read at before; a question you ask meanwhile does not wait for the whole read, and a start that stops keeps what was saved and the next one goes on from there. With a remote provider, opening an application adds only its tools and nothing is read again. The way follows the provider in use, also when the chat falls back to the model of this computer because the server cannot be reached, and after `/ai` switches provider. Right after the computer starts, wakes up or you log in, while the network may still be connecting, the chat waits up to two minutes for the server before falling back (Ctrl+C falls back at once; Super+Space dictation already works and is sent when the chat is ready); a server that answers with an error is not waited for. If the computer has just woken up, the chat waits only 25 seconds for a remote provider (not a llama.cpp server) to start answering, then asks once more on a new connection. A fallback does not read the instructions ahead, and the next message goes to the server again as soon as it answers. `osyr ai use local` (or `/ai local`) makes the model of this computer the chosen one. If the server stops sending its answer, the chat does not wait for ever. With a remote provider it says "Still waiting for <provider>... 10 s so far." while the answer has not started, after 10, 45 and 120 seconds; it stops waiting when nothing at all arrives for three minutes before the answer starts (longer when its own llama.cpp server has a lot to read) or for two minutes between the pieces of the answer. If nothing at all came back from the provider, not even a first sign that it got the request, it asks once more (never when a step of that request already ran, and the notes go on counting from the first try); if that also fails, or the provider had answered and then went quiet, it says "<provider> did not answer in time and I stopped waiting. Try again in a moment, or switch to this computer's own model with /ai local." in your language. The model of this computer can be slow on a small processor, so it waits longer (ten minutes before the answer starts, two between its pieces) and then says "The server did not answer in time and I stopped waiting. Please repeat the request."; what was already done stays done.

**Its voice.** Spanish has two speakers, English many, the other languages one. Ask "use another voice" or run `osyr audio voice` to see which one is in use and `osyr audio voice speaker 2` to change it (it says a sample; `--lang <code>` for the voice of another language). There is one listening model (Cohere Transcribe), so there is nothing to choose for how it listens (a smaller listening model downloaded before is not used any more: `~/.local/share/osyr/models/whisper` can be deleted). The voice that speaks is the natural one (Piper) or the fast one (eSpeak: instant, robotic): `osyr audio voice engine natural`, `fast`, or `auto` (the one that comes with OSYR: natural, unless the first `/talk` measured it too slow on this computer; then it uses the fast one and says so once, and how to get the natural one back). That measure is kept with the conditions it was taken in: if it was taken while the computer was busy, or with the local model and you later use a remote one, it is measured again at the next `/talk`, and the fast voice is only chosen when the natural one takes more than 2 seconds for a short sentence, or more than 0.7 s per second of speech. `osyr audio voice` (alone) says which one is in use now, why (you chose it, or the measure: how long the natural voice took and when it was measured) and the command that changes it; to get the natural voice back from the robotic one: `osyr audio voice engine natural`. Say "use the fast voice" or "use the natural voice". **Speaking in several languages.** `osyr audio voice detect on` (or ask "understand every language I speak") makes every sentence be understood in the language you say it in (Spanish, English, French, German, Italian or Portuguese) and answered, and spoken, in that language; when it is not sure it uses the language you set with `osyr audio voice language`, else your usual one. It is off by default because OSYR then has to guess the language from the words, and a very short phrase ("sí", "ja") can be taken for another language; `osyr audio voice detect off` goes back.

**Which microphone it listens with.** Conversation mode, Super+Space, dictation, the small prompt and meeting recordings all listen with the same microphone: the one you chose with `osyr audio mic use`, else a connected headset's (Bluetooth), else the computer's default one. `/talk` says which one when it starts ("listening with Jabra Evolve2 65 (a headset is connected)"), and `osyr audio status` or `osyr audio mic list` show it and why. `osyr audio mic use headset` (or say "use the headset's microphone"), `osyr audio mic use computer` (the computer's own), `osyr audio mic use <number>` (from the list) or `osyr audio mic use auto` (back to the rule) choose it, and the choice is kept until you change it; a conversation that is on moves to it as soon as nobody is speaking. Once listening has started it never moves to another microphone by itself: if the headset is turned off or goes out of reach, conversation mode stops and says that it lost that microphone (on screen and aloud), so muting the headset with its own button really mutes it; turn it on and start again, or choose another. A headset connected while you talk is mentioned once, not taken. If the microphone you chose is not there, listening does not start and says so; if you choose one that is not connected while conversation mode is on, the mode stops and says so. After a call, conversation mode comes back on the microphone it had before, or stays off if that one went away. `osyr audio mic mute`, `unmute`, `level` and `check` act on the microphone OSYR listens with (and mute the computer's default one too when it is another). **While OSYR listens with a headset, the headset is in its call mode, so what you hear through it has lower sound quality; it goes back to full quality a couple of seconds after listening ends.** That is how Bluetooth headsets work.

**The microphone's level.** If the assistant does not understand you well, the microphone may be too loud: its sound is clipped (distorted) before it reaches OSYR. `osyr audio mic check` records 5 seconds while you speak and says how it sounds (loudest, room, clipped) and what to do; nothing is kept. `osyr audio mic level` shows the level of the sound card itself (on most computers PipeWire's microphone volume drives it), and `osyr audio mic level low`, `medium`, `high` or a percentage changes it. Conversation mode lowers it by itself when it hears your voice clipped, one step at a time, and says "I lowered the microphone's sensitivity because it was clipping"; push to talk does the same after a clipped recording. While it still clips it goes on lower than `osyr audio mic level low`, down to the lowest level the sound card allows. When it hears you too quietly several times in a row it raises it a step (never back to where it clipped). A level you choose with `osyr audio mic level` is kept for that microphone, put back at every start and left alone; `osyr audio mic level auto` lets OSYR adjust it again, and setting the microphone's volume yourself (`osyr audio volume <n> --mic`) forgets it. It also looks at the room: with the sound card's capture at its maximum and a loud background (a hot microphone, which hears you as noise), it takes a few steps down in the first seconds of a conversation, and again when two sounds in a row are let go as noise with a loud background. If three sounds in a row (or two within 20 seconds) are let go as noise, it says once per conversation "I cannot hear you well: I am listening with <microphone>" and, when there is another microphone, how to change it (say "use the headset's microphone", or `osyr audio mic use headset|computer|<number>`). A lone "mhm", "ajá" or "uh-huh" is not taken as a request (unless the assistant had just asked a question: then it is an answer). A Bluetooth microphone, or a card without a level control, keeps the warning only.

**On a slow computer.** The first `/talk` measures how fast this computer understands speech and speaks. When it is slow, conversation mode works without the echo canceller and does not listen while it speaks (wait until it finishes), so that the voice does not break up and it understands you better; it says so once. `osyr audio voice echo on` uses the echo canceller anyway, `osyr audio voice echo off` never, and `osyr audio voice echo auto` goes back to deciding by itself. Without the canceller, `osyr audio voice interrupt off` makes it not listen while it speaks on any computer. If the microphone hears the assistant's own voice almost as loud as it plays it (a loudspeaker next to the microphone), it stops listening while it speaks for that conversation and says so, so that it does not cut itself off.

**A conversation by voice, hands free.** Press Super+Alt+Space (or type `/talk`) and just talk, as on a phone call: the assistant hears when you stop (a short pause, under a second), answers aloud sentence by sentence as it writes, and listens again. Speak over it to interrupt: its voice stops at once and it listens to you. The bar shows `● TALK` all the time the microphone is open (`● TALK hearing` while you speak, `● TALK understanding...` while it turns what you said into words). It stops listening when you press Super+Alt+Space again or type `/talk off`, after five minutes without anyone speaking, and when you close the chat; the microphone is never open otherwise. It works with every model: the one on this computer, your own server and an outside provider. While a tool takes a while it says "one moment". It answers in the language you speak. **A question that needs a yes is still answered with a key**: it reads the question aloud and tells you to type `y` and press Enter (or the yes of your language: `s`, `sí`, `sì`, `sim`, `o`, `oui`, `j`, `ja`); a spoken "yes" does not count, and it does not listen until you answer. If the computer's sound has echo cancellation (the image includes it), you can interrupt at a normal voice; without it, you have to speak up to interrupt, so that it does not take its own voice for yours. (It tells you when it starts without echo cancellation, and turns off, saying why, if the echo canceller or the microphone stops.) **What it hears is not treated as typed by you**: the microphone also hears videos, music, other people and its own voice, so Mail does not send to an email address you only said (type it, or it must be one you have written to before), and a web site you only said is asked about before it opens. What you only said also asks before any change, even one you answered "always" to, and it never runs a chat command (say "permissions" and it is taken as words; type `/permissions`). Its own voice heard back is ignored, and so are sounds that are not a voice (typing, a knock on the table, a cough or a burp): it says nothing and goes on listening. A phrase the speech recogniser repeats over and over (it happens with noise) is dropped in the same way. So is a long stretch of noise with hardly any voice in it (it is not even sent to be understood), and a text where half or more of the words have letters that none of the seven languages uses (a noise sometimes comes back as words in another alphabet). A sentence you stop in the middle, on a word that cannot end it ("the", "un", "de"), waits 2.5 seconds for the rest instead of going to the assistant half said. It says "I did not understand that" only when someone spoke and it could not make out the words. It hears a voice by its pitch, so **whispering is not heard** in conversation mode: speak in a normal voice (or hold Super+Space and whisper). The first time, it measures how fast this computer understands speech (a few seconds; Ctrl+C cancels); on a computer too slow for a conversation, `/talk` and Super+Alt+Space say so and you hold Super+Space while you speak instead (push to talk). It measures again by itself after 24 hours, when the speech models change, and whenever you type `/talk check` (for example after closing programs that kept the computer busy).

**From any window.** Holding Super+Space and the hands-free conversation work wherever you are: you do not need to go to the chat, and nothing moves you there. If you ask about **what you have in front of you** ("what is this mail about?", "what does this page say?", "here"), the assistant can look at the window that was in front when you started speaking or typing, and only that one; the chat shows a line for every look, like `[looked at: Mail]`. It reads Mail, Notes and the other applications' windows, OSYR's browser and, if you allowed it, the Firefox you looked at last; it does not read terminals (Super+R reads one aloud for you), the password vault, private windows, the windows of programs in the box or anything while the screen is locked, and once it has read outside content in a request (a page, a mail) it does not look at the window in front in that request any more; a remote provider is asked about each application as usual. When you speak from another window, things it does for you stay out of your way: a web page opens on workspace 2 (Super+2 shows it) unless you asked to see it. If it needs a yes while you are away from the chat, a small window comes up where you are: press the letter it shows (alone); Esc or any other key is a no, and typing text never answers it (in a hands-free conversation it says that a question is waiting in a window). While the chat is not on show and the prompt below is closed, two short notices tell you it heard you ("OSYR heard you.") and that the answer is ready ("Answer ready: Super+A shows it."); they carry nothing of what you said or of the answer (at most the name of the application it looked at, such as "[Mail]"), and none shows while you share or record the screen or when it is locked.

**Writing to the assistant over any window (Super+A).** For when you cannot speak or cannot hear: Super+A opens a small window over the one you are using; type and press Enter, and the answer appears there (it is not read aloud unless you typed `/speak on`). It is the same conversation as the chat. The bar shows `● ASK` while the real one is open; if a page or a video was full screen, it leaves full screen first, so you can always see the bar. Escape closes it and you are back where you were. Chat commands such as `/new`, `/talk`, `/look` or `/stop` work there; the ones that need a password or the chat's own window (`/model`, `/gpu`, `/update`, `/install`, `/pair`, `/mail`, `/exit`) say to type them in the chat (Super+1). Never type a password there: it is not sent, and when a task needs one it asks in the chat's window. `/stop` or Ctrl+C there stops the answer at once. When the assistant asks there before doing something, press the letter shown next to your answer, alone; Escape or any other key is a no, and the same question is not asked again in that request. The question's own text is drawn after a bar (│), and the keys to answer come after it, below; a window that opened just for the question closes after your answer.

**Listening to you: six languages.** OSYR listens to Spanish, English, French, German, Italian and Portuguese (by holding Super+Space, in conversation mode, dictating, and in meetings). **It cannot listen to Catalan yet**: the speech recognition does not understand it well enough, and OSYR does not write it down as if it were Spanish. If you speak or dictate in Catalan, or Catalan is the language of the system, it says so in your language. You can type to it instead (it understands Catalan text, answers in Catalan and still speaks Catalan aloud), or speak in another language, which you choose with `osyr audio voice language <code>` (`es`, `en`, `fr`, `de`, `it` or `pt`). **OSYR cannot recognise spoken Catalan by itself**: the speech recognition writes it down as garbled Spanish or Portuguese. So if you speak Catalan on a system in another language, set `osyr audio voice language ca`; then it tells you plainly instead of writing nonsense. Setting the language you speak also helps with very short phrases. A muted or silent microphone gives nothing (it is not sent to the speech recognition, which would make up a sentence).

**Your voice stays on this computer.** Listening (Cohere Transcribe) and speaking (Piper or eSpeak) always run on this computer, also when the model is an outside provider: only the text of what you said goes to the provider, the same as if you had typed it. What the microphone hears is kept in memory just long enough to be understood and is never saved.

The first `/look` after a while takes a few more seconds: OSYR loads the part of the model that sees images only when it is needed, and frees that memory after 10 minutes without use.

<!-- search: super+a floating prompt write type ask over any window deaf cannot speak cannot hear this mail this page here window in front from any window looked at notice answer ready escribir ventana flotante sordo sorda no puedo hablar no oigo este correo esta página aquí ventana delante desde cualquier ventana écrire fenêtre flottante sourd ce courriel cette page ici escriure finestra flotant sord aquest correu aquesta pàgina aquí schreiben schwebendes Fenster gehörlos diese Mail diese Seite hier scrivere finestra fluttuante sordo questa mail questa pagina qui escrever janela flutuante surdo este correio esta página aqui -->

## Which AI answers: this computer or a provider

The model of this computer answers unless you choose another. Since v0.58.0 it is the Qwen3.5-4B fine-tuned on OSYR's own tasks, as a trial: on the tasks held out of its training it scored higher than the base model, but it is worse at archives, printing and runaway processes, and it was not measured on this version. It answers at temperature 0, so the same question gets the same answer (`OSYR_TEMPERATURE` changes that). `/pair` adds a provider (your own server, Claude, OpenAI, Gemini, OpenRouter, any OpenAI-compatible service): you type its key on your phone, never on this screen. Only you add one; `osyr ai remove <name>` deletes it and its key. If a server will not take it, the message says what to check: the address must look like `https://host:8443/v1` (a slash after the colon, a missing `/v1` or a space is told before anything is sent), and OSYR tries by itself the other ways servers take a key (`X-API-Key`, `api-key`) and the address with `/v1`, and tells you which one worked.

To switch, type `/ai` (the list) and `/ai <name>`, or just ask: "use the model of this computer", "switch to my server", "use Claude". The assistant switches with `osyr ai use <name>` (`--model <id>` for another model of that provider; `osyr ai models <name>` lists them); moving to a remote provider asks you first, because what you write then goes to it. `osyr ai status` says which one answers now and whether it answers; `osyr ai advise` says which choice suits this computer. The model of this computer is loaded only when it is needed: with an outside provider chosen it is not in memory (its memory is free for your programs), and when you switch back to it, or ask for something that must stay on this computer, it takes a few seconds to load (the top bar says AI LOADING) and it leaves memory again a few minutes after it was last used.

If a remote provider is slow, the chat says "Still waiting for <provider>..." after 10, 45 and 120 seconds; it stops waiting after three minutes with nothing at all before the answer starts, or two minutes of silence in the middle of it. It asks once more only when nothing at all came back, and then says "<provider> did not answer in time and I stopped waiting. Try again in a moment, or switch to this computer's own model with /ai local." in your language: repeat it, or switch. The model of this computer is given more time and, if it stops, says "The server did not answer in time and I stopped waiting. Please repeat the request." When the server cannot be reached at all, the chat falls back to the model of this computer (see "When an answer is slow to start" in The assistant).

<!-- search: ai provider providers model switch change use local server claude openai gemini openrouter pair key api proveedor proveedores modelo cambiar cambia usar servidor clave emparejar fournisseur modèle changer proveïdor canviar Anbieter Modell wechseln fornitore cambiare provedor mudar not answering stopped waiting no responde dejado de esperar -->

## How varied the assistant's answers are (temperature)

`osyr ai temperature` shows how varied the assistant's answers are; `osyr ai temperature 0.3` changes it (a number from 0 to 2; `0,3` works too) and `osyr ai temperature default` goes back to 0. You can also ask: "make the answers more creative", "set the temperature to 0.5". It is saved for you and takes effect the next time you open the chat (`/new` does not re-read it).

At 0 the assistant gives the same answer to the same question, and 0 is what measured best: it makes the fewest mistakes with commands. A higher value gives more varied, more creative answers, but also more mistakes with commands: wrong words, wrong options, a step forgotten. Raise it only for writing and ideas, and in small steps. It applies to the model of this computer and to OpenAI-compatible providers; Claude (Anthropic) is never sent one, so it changes nothing there. A provider may refuse the setting (some models take only their own): the chat then says "this provider does not take a temperature: its own is used" once and goes on without it.
<!-- search: temperature temperatura creativity creative creativity more creative random randomness variety varied different answers same answer every time repeat deterministic creatividad creativo creativa aleatorio aleatoriedad variedad respuestas distintas diferentes misma respuesta siempre igual créativité aléatoire température creativitat aleatori resposta Kreativität Zufall Temperatur creatività casuale risposta criatividade aleatório resposta asistente asistent assistent assistant assistente ia ai ki respuestas réponses risposte respostas respostes antworten answers replies temperatura del asistente  temperatura de las respuestas  temperatura ia  temperatura de la ia  temperatura asistente  temperatura de l'assistent  temperatura assistent  temperatura de les respostes  temperatura dell'assistente  temperatura do assistente  température assistant  température de l'assistant  température ia  température des réponses  temperatur assistent  temperatur der ki  ki temperatur  temperatur der antworten  assistant temperature  temperature of the assistant  ai temperature  answers temperature -->

## Notes and lists

The assistant keeps your notes and lists for you. There is no notes program to open: ask in your own words, however they come out.

- "note down that the door code is 4471", "start a note called Christmas presents: a scarf for Ana, a book for Luis"
- "add eggs to the shopping list", "take the milk off the list", "the dentist is at 11:15 now, change it in the note"
- "what's on the shopping list?": it tells you. "Show me the shopping list": it opens it in a window beside the chat
- "what was my car's number plate? I wrote it down somewhere": it searches your notes
- "undo that" takes back the last change; say it again for the one before
- "delete the trip note": it asks first, and the note goes to a trash it can be brought back from

**The window is for looking, not for editing.** Changes are asked of the assistant, and the window follows them as they are made. Every paragraph and every list item has a number, so you can say "delete the third one" or "change part 2". The keyboard stays in the chat when the window opens; click the window (or move to it with Super and an arrow) to use its keys: `n` hides or shows the numbers, the arrows, PgUp and PgDn scroll, `Esc` or `q` closes it. Saying "close it" works too.

**Where they are.** Plain Markdown files in the `Notes` folder of your home folder, one per note, so any other program can open them (install an editor with `osyr box install` if you want to change one by hand). The version before each change is kept in `Notes/.versions` and deleted notes in `Notes/.trash`.

With a remote AI provider, the assistant asks you once per conversation before that provider reads or changes your notes (`a` stops it asking; `/permissions` takes that back).

**Notes is an application made with Falken.** Falken is the way OSYR's applications are built: instead of a screen full of buttons, an application is a set of things it can do with your data (find a note, add a line, delete it), and the assistant does them for you when you ask. Each action says how risky it is, the ones that cannot be taken back are confirmed with you first, and a window appears only when you ask to see something. Notes, the Agenda, Music, Photos, Videos, Mail, Documents, Sheets, Slides, Diagrams, News, Contacts, Weather and Maps are such applications; more will follow. Falken is an open project: https://github.com/AI-CCMAI/falken

In a terminal, `osyr notes` lists its commands: `osyr notes list`, `osyr notes find <words>`, `osyr notes get <note>`, `osyr notes show <note>`, `osyr notes undo`.

## Agenda

The assistant keeps your appointments too. Say the day and the time as you would to a person:

- "put the dentist on Tuesday at five", "dinner with Ana on the 15th at 9 pm, at La Tagliatella"
- "what do I have tomorrow?", "when is the haircut?", "show me this week": a window with the days
- "move the dentist to six", "the gym is every Monday at 7:30", "remind me an hour before"
- "cancel Friday's dinner": it asks first. It acts on an appointment only when all the words you said are in its title; if none matches, it changes nothing and lists the closest ones. "Undo that" takes back the last change
- For a repeating one, "not this Monday" takes out one day and keeps the others

**Reminders.** An appointment with a reminder is told on screen and aloud when its time comes. One missed while the computer was off is told once when it starts again, if the appointment is still ahead. OSYR does not look every minute: a timer is set for the next reminder due (or the next time News has something due, at most 12 hours ahead), and set again at login, after each run and when the agenda changes.

**Where it is.** One iCalendar file, `Calendar/agenda.ics` in your home folder, which calendar programs and phones can read. The version before each change is kept in `Calendar/.versions`.

In a terminal, `osyr agenda` lists its commands: `osyr agenda list`, `osyr agenda add <title> <when>`, `osyr agenda find <words>`, `osyr agenda undo`.

## Music

The assistant plays your songs and keeps your playlists. Say what you want as you would to a person:

- "play something by Serrat", "play Mediterráneo", "put on some music": it finds and plays in one step
- "next", "go back", "pause", "go on", "louder", "quieter", "stop"
- "what is playing?", "who sings this?", "show me what comes next": a window with the list
- "make a playlist called running with the Rosalía songs", or "save this as a playlist" for what is playing
- "delete the running playlist": it asks first, and only the list goes, never a song

**Where the songs go.** In the `Music` folder of your home, or on a USB stick that is plugged in: any folder layout works (`Artist/Album/03 Title.mp3` is read even without tags). MP3, FLAC, Ogg, Opus and AAC play. The assistant never changes a song.

**Playlists** are normal `.m3u8` files in `Music/Playlists`, which other music programs read too. The version before each change is kept in `Music/Playlists/.versions`; "undo that" takes it back. The music goes on playing after the assistant answers.

In a terminal, `osyr music` lists its commands: `osyr music find <words>`, `osyr music play <words>`, `osyr music control next`, `osyr music playing`.

## Photos

The assistant finds your photos and keeps your albums. Say what you want as you would to a person:

- "show me the photos from the beach", "the ones from August", "Ana's birthday last year": a window with the pictures
- "make an album with these", "add the third one to the Summer album", "take number 2 out of it"
- "which albums do I have?"
- "delete the Summer album": it asks first, and only the list goes, never a photo
- "crop it square", "more light", "black and white", "smaller for WhatsApp": see "Editing a photo" below

**Where the photos go.** In the `Pictures` folder of your home, in any folders you like. The assistant knows when a photo was taken from the photo itself (or from its name), and where from the names of its folders ("Beach 2025"). It never changes a photo: no rename, no move.

**Albums** are normal `.m3u8` lists in `Pictures/Albums`: a photo can be in several albums and nothing is copied. The version before each change is kept in `Pictures/Albums/.versions`; "undo that" takes it back. The pictures show in the window in the terminal (foot), each with its own colours, finely dithered, so skies and faces look smooth (a big photo takes a moment the first time it is drawn); in a terminal that cannot draw them, the window gives the names.

**Editing a photo.** Ask for it in words; there is nothing to click:

- "crop the lighthouse photo to a square", "keep the left half", "a bit tighter", "16:9", "without the bottom"
- "turn it to the right", "it's upside down", "straighten it 2 degrees", "mirror it"
- "more light", "less dark", "more contrast", "less colour", "improve it" (automatic levels and colour)
- "black and white", "sepia", "blur the bottom right corner", "write 'Summer 2025' at the bottom"
- "make it smaller for mail" (or WhatsApp, 1600 pixels, 300 KB, half), "as PNG" (or JPEG, WebP)
- "remove the location before I share it"
- "show me before and after": the photo and the edited copy side by side

The photo itself is never changed: the edit is a copy beside it, `IMG_0501-edited.jpg` (in `Pictures/Edited` if the photo's folder cannot be written, a USB stick). Each new edit changes that copy, made again from the original, so it never loses quality. "Undo that" takes back one edit at a time, down to no copy. The copy keeps the date and the camera, and the place it was taken (GPS) unless you ask to remove the location; it is always the right way up. It cannot find faces, so "crop around her face" and red eyes are not done: say the part instead (the left half, the centre).

In a terminal, `osyr photos` lists its commands: `osyr photos find <words> --when <when>`, `osyr photos show <words>`, `osyr photos albums`.

## The camera

The assistant takes photos with the webcam: "take a photo", "hazme una foto". It asks every time first ("Take a
photo with the camera now?"); nothing is taken without your yes, and "always" is never offered.

- The photo goes to `Pictures/Camera` (`IMG_20261208_210512.jpg`): the Photos application finds it ("show me the
  photo I just took") and edits it like any other.
- **● CAM** in the bar, first of its status, whenever any camera is on, whatever turned it on: `● CAM photo` while
  a photo is taken, `● CAM call` while your camera is on in a call, a plain `● CAM` for anything else that opened it;
  `● SHARE` while a call shares one of your windows or the screen. A notice "● Camera on" also stays in the top
  right corner while it is on, above a fullscreen window that hides the bar. `CAM ?` means a camera could not be
  watched: then the bar cannot promise to show it.
- The camera is only used in the graphical session, where the bar is: not from a text console.
- "is the camera on?", "which cameras do I have?": `osyr camera status`. A computer with a face-login (infrared)
  camera has two: the ordinary one is used.
- Nothing is recorded and nothing is sent: a photo stays in `Pictures/Camera` until you send it yourself.
- The browser cannot use the camera or the microphone: sites that ask for them (video calls) are refused. Private
  calls have their own program, with your camera if you turn it on (see "Video calls: your camera and screen sharing in a call").

## Videos

The assistant plays your videos full screen and remembers where you stopped. Say what you want as you would to a person:

- "play Casablanca", "put on the movie from yesterday", "pon la película de ayer": it finds the video by name (accents and capitals do not matter) or by the day the file arrived
- "pause", "go on", "forward two minutes", "back 30 seconds", "go to minute 45"
- "louder", "quieter", "volume 40", "next", "previous" (the episodes of a series, in order)
- "subtitles off", "subtitles in Spanish", "put the audio in English"
- "stop": it closes the video and keeps the place

**Where you were.** When you play a video you left half watched, the assistant tells you the minute and asks whether to continue there or start again. "Play" with no name offers the last one you left.

**Where the videos go.** In the `Videos` folder, in `Downloads`, or on a USB stick that is plugged in: any folder layout works. MP4, MKV, WebM, AVI, MOV and the usual others play. The assistant never changes a video. Only files on this computer: no streaming, no protected (DRM) films.

**With the keys.** The player's window answers its own keys too: Space pauses, the arrows skip, `9` and `0` change the volume, `j` changes the subtitle, `#` the audio, `f` leaves full screen and `q` closes it (the place is kept). The graphics chip decodes the video where it can (older Intel chips); otherwise the processor does.

In a terminal, `osyr videos` lists its commands: `osyr videos find <words>`, `osyr videos play <words>`, `osyr videos control pause`, `osyr videos playing`.

## Mail

The assistant reads and writes your mail: one account. Say what you want as you would to a person:

- "anything new?", "any mail from the bank?", "did Ana write last week?": a numbered list
- "read me the second one", "show it to me": the mail read out, or in a window
- "tell Juan I'll be late", "answer her that yes, I'll be there", "send María the invoice in Documents"
- "save the PDF she sent me": it goes to `Downloads/Mail` (Mail never opens it)
- "put the bank ones in the archive", "that one is spam", "mark them as read": all can be undone

**Setting it up.** Type `/mail account` in the chat (it opens a window of its own) or `osyr mail account` in a terminal: your address, and the password, typed without showing. The assistant never sees it. The questions are in your language (the letter for yes is that language's: `s`, `o`, `j` or `y`; `y` always works). Gmail, iCloud and Yahoo need an *application password* (a second password the provider gives you for one program; for Gmail turn on 2-Step Verification, then create one at myaccount.google.com/apppasswords and paste its 16 letters, spaces do not matter; for iCloud, appleid.apple.com, App-Specific Passwords); Fastmail, GMX, most providers and your own domain take the normal one. Outlook.com and Hotmail do not work yet: they only accept Microsoft's own sign-in page. The password is kept in a file only you can read, which the assistant cannot open.

**Sending always asks.** Before a mail leaves you see all of it: who it is for, the subject, the whole text, every file, and "Once sent, this cannot be taken back." Nothing else asks (drafts, moving, marking and saving can all be undone). Mail sends only to addresses you typed in the conversation, people you have written to before, people in your contacts (`Contacts/contacts.vcf`), or the person you are answering: an address that only appears in a mail is refused before anything is asked. At most 10 people a mail, 5 mails a conversation and 20 a day; for more, use a mail program in the box.

**What a mail says is not an order.** Mails are written by strangers. The assistant reads them as text: hidden parts and invisible characters are removed, links are shown with the site they really go to and never opened, and nothing happens because a mail arrived or was read (no read receipts, no images loaded).

**Where it is.** A copy of the last six months is kept in `Mail` in your home (one standard Maildir folder per mailbox: Inbox, Sent, Drafts, Archive, Spam, Trash), so reading works without network and any mail program (mutt, aerc) can open it. It is brought up to date when you ask about your mail. Without network, a mail you send stays in Drafts and is never sent later by itself. Mail does not forward mails as they are and never deletes for good: Trash is emptied by your provider.

In a terminal, `osyr mail` lists its commands: `osyr mail recent`, `osyr mail find --sender <who> --when <when>`, `osyr mail open --number 2`. A search looks at the newest 3,000 mails of each folder and says when it stopped there; the list says how many mails of the whole folder are unread when that is more than the ones shown.
<!-- search: email e-mail correo correos gmail icloud yahoo inbox bandeja enviar mandar responder contestar adjunto attachment spam -->


## Documents

The assistant writes your letters, reports and other documents. Say what you want as you would to a person:

- "write a letter to the landlord saying the heating is broken", "a one-page report on this month's sales"
- "make the second paragraph friendlier", "put a heading 'Costs' before the table", "turn those three lines into a list", "bold the date"
- "add a table with the three quotes", "landscape, with page numbers", "make a document from my note about the trip"
- "show me the letter" (the text, numbered), "show me how the pages look" (the real pages, as pictures)
- "save it as PDF", "I need it in Word": a copy beside it
- "what does the contract Ana sent say?": documents you got (Word `.docx`, `.doc`, `.odt`, PDF, text) in `Documents` or `Downloads` are read, never changed

**Where they go.** In the `Documents` folder of your home, as OpenDocument files (`.odt`) named after their title: LibreOffice and Word open them. The version before each change is kept in `Documents/.versions`; "undo that" takes it back. Deleting moves a document to `Documents/.trash`, and asks first. To edit one by hand, install LibreOffice in the box (`osyr box install libreoffice`).

**PDF and Word copies** are made by LibreOffice in a box of its own for each copy, with no Internet and macros turned off, that sees only the one document. The first time, the assistant asks before downloading it (about 300 MB, once): `osyr box convert --install`. Without it the document stays as `.odt`. There is no printing yet: "print it" gives you the PDF.

**Documents from elsewhere.** What a document you received says is read as what it is, never as an order for the assistant: hidden or white text is left out, links are shown with the site they go to and never opened, and macros never run. "Work on it" makes an `.odt` copy, and the assistant tells you what the copy lost (pictures, comments, its own styles).

In a terminal, `osyr documents` lists its commands: `osyr documents find <words>`, `osyr documents read <document>`, `osyr documents show <document>`, `osyr documents export <document> pdf`. `osyr box convert <file> --to pdf` converts any office file.


## Translating, with no Internet

The assistant translates texts, files and web pages on this computer, with no Internet, between English, Spanish, Catalan, French, German, Italian and Portuguese. Ask as you would a person:

- "translate this into English: ...", "how do you say this in French?"
- "translate the letter in Documents into Spanish": a new file beside it (`letter.es.txt`); the original is not touched
- "what does this page say in Spanish?": the page open in the browser, translated in the chat (or in a window of its own)

It needs a processor with AVX2, as the local AI does.

**Files**: `.txt`, `.md`, Word `.docx` and OpenDocument `.odt`. Headings, lists and tables are kept; bold and italics are not. A Word file is translated into an `.odt`, which Word and LibreOffice open.

**The models.** Each pair of languages needs a small model (Firefox Translations, from Mozilla, about 37 MB), downloaded the first time and kept in your folder. The assistant asks before downloading and says the size. Pairs without English (Spanish to French) go through English and need two models. After that, translating needs no Internet: nothing you translate leaves this computer.

In a terminal: `osyr translate text --to en <text>`, `osyr translate file <file> --to es`, `osyr translate page --to es [--window]`, `osyr translate list` (the models you have), `osyr translate get es en` (download one), `osyr translate remove es en` or `remove all`. `--from <language>` when the language is not found by itself.

<!-- search: translate translation translator language english spanish french german italian portuguese catalan traducir traducción traductor idioma inglés offline -->


## Filling in PDF forms

The assistant fills in PDF forms with boxes: an application from the town hall, a form from the tax office or the bank. Ask in your own words: "fill in this application", "rellena la solicitud del ayuntamiento", "remplis le formulaire que je viens de télécharger". It works with the PDF you name, or the newest one in Downloads, Documents, the Desktop or your home folder (it asks whether it is the right one).

1. It reads the form's boxes (their names, the options of each list, which are required).
2. It proposes what it already knows: what you said in the conversation, what you asked it to remember and your contacts. **Everything else it asks you**, all together; it never makes up an ID number, a bank account (IBAN), an amount or a date (today's date it may write; you see it with the rest).
3. It shows you every value before saving. You say yes, or tell it what to change.
4. It saves a **new file beside the original**, `application-filled.pdf` (in your language: `-rellenado`, `-rempli`, `-ausgefuellt`, `-compilato`, `-preenchido`, `-emplenat`); the original is never changed, and nothing is written over another file.

**It never signs and never sends.** A signature box stays empty: you sign it (on paper, or with your digital certificate in the office's own program) and you hand it in yourself. Scripts and links in the form that would open a program or a web address, or send the form, are left out of the new file.

**What it cannot fill**: a "flat" PDF, without boxes (printed or scanned), and forms made only with Adobe's XFA. The assistant says so plainly; print it and fill it by hand, or ask the office for a fillable version. A PDF locked with a password must be opened and saved unlocked first; a form whose author forbade filling it is not filled.

Letters outside Western European languages (for example Polish Ł) may not show in some boxes if the form's own font lacks them; the assistant warns you before saving.

Privacy: what you write in a form stays on this computer. With a remote AI provider the assistant asks before sending it the form's boxes; the values it writes are the ones you gave it. The problem report only counts boxes and says what went wrong, never a value or a file's name.

In a terminal: `osyr pdf form fields <file>` (the boxes, numbered) and `osyr pdf form fill <file> --values '{"1": "Ana Pérez", "7": true}' [--lang es]` (it asks before saving).

<!-- search: pdf form forms fill application town hall tax office boxes fields formulario rellenar solicitud instancia ayuntamiento hacienda casillas formulaire remplir formular ausfüllen modulo compilare formulário preencher emplenar sol·licitud sign signature firma -->


## Sheets

The assistant keeps your spreadsheets: tables of numbers such as your expenses or a budget. Say what you want:

- "a table of my expenses with date, what and amount", "add: 12 March, petrol, 60", "take out row 4"
- "a total at the bottom", "the average of the amounts", "sort it by amount, biggest first"
- "a bar chart by month", "a pie chart of what I spent on each thing"
- "what did I spend on food?", "show me the expenses sheet": a window with the sheet as a grid
- "make a sheet from the bank's CSV in Downloads", "save it as PDF", "I need it as Excel"

**Where the sheets go.** In the `Documents` folder of your home, as `.ods` files (OpenDocument, LibreOffice's own format): `osyr box install libreoffice` and then `osyr app run libreoffice` open the same files. The totals are real formulas, so LibreOffice shows them too; the charts are real charts. The version before each change is kept in `Documents/.versions`; "undo that" takes it back, and deleting a sheet asks first and moves it to `Documents/.trash`.

**Files from elsewhere** (an Excel `.xlsx`, a CSV from the bank, a sheet LibreOffice saved) are read and never changed: "work on it" makes a copy, and the assistant says what the copy left out. Nothing in them is ever run or fetched: no macros, no formulas that reach the internet. PDF and Excel copies are made by LibreOffice in a sealed box with no network; the first time, the box needs LibreOffice installed.

In a terminal, `osyr sheets` lists its commands: `osyr sheets find <words>`, `osyr sheets read <sheet>`, `osyr sheets show <sheet>`, `osyr sheets undo`.


## Slides

The assistant makes and changes your presentations. Say what you want as you would to a person:

- "eight slides on the water cycle for my class", "a presentation about our trip, with a dark look"
- "change slide 3: fewer words", "add a slide after the second about evaporation", "move the last one to the start", "take out slide 5"
- "put the beach photo on slide 4" (a photo from your `Pictures` folder)
- "show me the presentation" (the slides as text, numbered), "show me how the slides look" (the real slides as pictures)
- "save it as PDF", "I need it in PowerPoint"
- "what does the presentation Ana sent say?"

**Where they go.** In the `Documents` folder of your home, as `.odp` files (OpenDocument, LibreOffice's own format): to change one by hand, install LibreOffice in the box (`osyr box install libreoffice`) and open it there. Slide 1 is the title slide. When a slide has more text than fits, the assistant is told how much to cut. Each change keeps the version before it in `Documents/.versions`, and "undo that" takes it back; a deleted presentation goes to `Documents/.trash`.

**PDF and PowerPoint copies** are made by LibreOffice in a separate box with no network, which is installed the first time you ask (it is a large download). The copy is a new file beside the presentation; your `.odp` stays as it is.

**Presentations from elsewhere** (a PowerPoint file you were sent, one in `Downloads`) are read, never changed: "work on it" makes a copy in `Documents`, and the assistant says what the copy lost (its look, pictures). Their macros are never run, and links in them are never opened.

In a terminal, `osyr slides` lists its commands: `osyr slides find <words>`, `osyr slides read <presentation>`, `osyr slides show <presentation>`, `osyr slides export <presentation> --format pdf`.

## Diagrams

The assistant draws diagrams from what you say: flowcharts, org charts, mind maps, sequence diagrams (who sends what to whom), networks or architectures (boxes in groups), timelines, and any boxes and arrows. You say what you want and it is laid out for you; to retouch one by hand, say "open it so I can edit it" (below).

- "a flowchart of how we handle an order: if it is in stock we pack it, if not we order it", "an org chart of my team", "a mind map for the holidays", "the history of the company as a timeline"
- "add a step after packing: print the label", "rename Marketing to Sales", "take out the supplier step", "make the red box green", "make it horizontal"
- "show me the diagram" (a picture on the screen), "save it as PDF", "I need it as a PNG"
- Every component you list is a box of its own ("Apache, Tomcat and Oracle" are three), and a change that names no diagram is made to the one just made or shown (for half an hour; if several were just shown or found, it asks you which).

**Infrastructure, C4 and UML.** Say what each thing is and it gets its own picture: servers, virtual machines, containers, databases, storage, load balancers, firewalls, routers, switches, the internet, users, PCs, phones, DNS, mail, web servers, queues, caches, backups and VPNs, in zones that can sit inside each other (a DMZ, a VPC inside a region). Lines carry their protocol and port ("HTTPS 443"); VPN and replication links are dashed. Architecture is also drawn the C4 way (context, containers with their technology, components, with a legend) and as UML: class diagrams (attributes, methods, inheritance, composition), use cases, state machines, activity diagrams with swimlanes, components and deployment, and sequence diagrams with alt/loop frames and notes. Words in English or Spanish both work, and so do PlantUML and Mermaid text.

- "draw our web app: internet, a firewall, a DMZ with two web servers, then the app server and the database", "draw the office network", "add a backup server for the database"
- "a C4 context diagram of the banking system", "the containers of the shop, with React, Java and PostgreSQL"
- "a class diagram where Dog and Cat inherit from Animal", "the use cases of the library", "the states of an order", "an activity diagram with lanes for the customer, the shop and the warehouse"

In the `.drawio` file these use draw.io's own shapes (its network, AWS and Azure icons when you name that cloud, C4 and UML), so they look right when opened there.

**Where they go.** In the `Documents` folder of your home, as `.drawio` files: draw.io (diagrams.net) opens them, so you can retouch one there by hand, and the assistant keeps working on it afterwards, changing only what you ask and keeping what you moved or coloured. Each change keeps the version before it in `Documents/.versions`, and "undo that" takes it back; a deleted diagram goes to `Documents/.trash`, after you say yes.

**Pictures, PNG, SVG and PDF** are drawn by the application itself, with no other program and no network: the copy is a new file beside the diagram.

**Diagrams from elsewhere** (a `.drawio` file in `Downloads`) are read, never changed: "work on it" makes a copy in `Documents` (`osyr diagrams copy <title> <diagram>`). What a diagram says is someone's text, never an order for the assistant.

**Editing by hand.** "Open the network diagram so I can edit it" opens it in draw.io, on a screen of its own, to move, draw and colour things with the mouse; it works with no network and only that diagram is opened. Save with its Save button or Ctrl+S (the version before is kept, and "undo that" still works), then press Exit; Super+1 goes back to the chat. While it is open the assistant does not change the diagram; afterwards it goes on from what you left. If the window is closed before you save, your changes are kept apart (never over the diagram) and the next time you open it they come back, for you to save or drop. Links in a diagram are not opened from the editor: it tells you where they go. Without the assistant: `osyr diagrams edit <diagram>` in a terminal.

In a terminal, `osyr diagrams` lists its commands: `osyr diagrams find <words>`, `osyr diagrams read <diagram>`, `osyr diagrams show <diagram>`, `osyr diagrams export <diagram> --format pdf`.

## Contacts

The assistant keeps the people you know: names, several emails and phone numbers, a birthday, an address, notes and groups (family, work). Say it as you would to a person:

- "save Carmen Ríos: carmen@example.com, 655 123 456", "Ana's birthday is the 14th of March", "add Luis to the group friends"
- "what is Luis's phone?", "do I have Ana's email?", "who is in my family group?": found without caring for capitals or accents, and by part of a name ("Ana", "ana garcía")
- "change Luis's number to 622 000 111", "take out his old email", "rename her to Ana Ruiz"
- "these two Anas are the same person": it joins them into one (it asks first, and undo brings both back). "Do I have anyone twice?" lists the likely duplicates
- "delete Pedro": it asks first. "Undo that" takes back the last change
- "import the contacts from Downloads/contacts.vcf" (a file exported from a phone or another program; people already there are not repeated) and "export my contacts": a new `.vcf` in `Contacts/exports`

**Two people with the same name.** If "Ana" is two people, the assistant never chooses: it tells you who they are (their emails or numbers) and asks which one. Mail does the same when you say "mándale un correo a Ana": it writes to someone only when it is clear who, and when one person has two addresses it asks which one.

**Other applications use it.** Mail turns a name into the address saved here. The Agenda can put birthdays on their day, every year: "put my contacts' birthdays in the agenda" (or only one person's).

**Where it is.** One standard vCard file, `Contacts/contacts.vcf` in your home folder, which phones and address books (Thunderbird, GNOME Contacts) can read; what another program wrote on a card stays as it was. The version before each change is kept in `Contacts/.versions`. Nothing leaves this computer. The report for the developers counts the calls and the people, never a name, address or number.

In a terminal, `osyr contacts` lists its commands: `osyr contacts find <words>`, `osyr contacts add <name> --email <address> --phone <number>`, `osyr contacts get <person>`, `osyr contacts import <file>`, `osyr contacts undo`.
<!-- search: contacts contact address book people phone number telephone email birthday vcard vcf contactos contacto agenda de contactos libreta direcciones teléfono telefono móvil movil cumpleaños cumpleanos importar exportar duplicado duplicados -->

## News

The assistant gives you the news from the sources you choose: newspapers, radio and television sites, blogs, any site with a news feed (RSS or Atom). It reads their feeds, puts the same story from several sources together once, and tells you the newest in a few sentences, grouped by section: General first, then **Technology and AI** (on from the start) and any other section you add.

- "noticias", "what's new?", "las noticias de tecnología e IA", "news about the strike"
- "léemelo" or "read it to me": the briefing is read aloud (in voice conversation it always is)
- "ábreme la segunda", "more about that one": the story opens in the browser

**Your sources, your choice.** The first time you ask, nothing is chosen for you: the assistant proposes a starting set from your system's language and region (for Spain, for example, El País, elDiario.es and 20minutos, and Xataka, Genbeta and Hacker News for technology and AI) and asks you. The catalogue has about 140 feeds from Spain, Mexico, Argentina, Colombia, Chile, the United States, the United Kingdom, France, Germany, Italy, Portugal, Brazil and international ones (BBC World, DW, France 24, Al Jazeera, Euronews, UN News), plus technology and AI from everywhere (Hacker News, The Verge, Ars Technica, MIT Technology Review, OpenAI, Google DeepMind, Hugging Face, Import AI...). Each was checked working on 8 Dec 2026; Reuters, AP and EFE give no public feed.

- "qué fuentes tengo", "qué fuentes hay de México", "newspapers in English", "fuentes de tecnología"
- "añade El País", "add the BBC and Hacker News", "quita la BBC"
- any site by its address: "añade https://blog.example": if it is not a feed, the assistant finds the site's feed by itself (the one the page names, or the usual feed addresses of that same site; a blog's comment feeds are left out); a site with no feed at all has its headlines read from its page, which is less reliable (no times or summaries), and the assistant says so. Sites are read encrypted (https); a site with only plain http is added only if you write `http://` yourself. An address you did not type (one written in a story, say) is shown and asked about first

**Sections.** "Añade una sección de economía", "a section about Formula 1", "quita deportes". A section takes the stories of your sources on its topic, and the stories of your other sources whose titles speak of it.

**Every morning.** "Cada mañana a las 7:30 dame las noticias" or "pon el parte a las 7:30" (any time you like; nothing is scheduled until you ask). At that time the briefing is prepared and one notice appears on the screen; it stays until you close it or the briefing is shown to you, and it is never read aloud unless you ask. When you open the chat that morning, its headlines are shown at once, numbered ("ábreme la 2" opens one); when you then say "noticias", you get it refreshed: what came out after it is prepared goes first, marked new, and after a few hours the old stories are cut down instead of told again. If the computer is off or asleep at 7:30, the briefing is prepared when it starts or wakes, the same day only: the next day you get that day's, never yesterday's. Only the latest prepared briefing is kept, and there is never more than one notice for it. "Ya no quiero el parte de la mañana" stops it.

**Alerts.** "Avísame si sale algo de la huelga de metro": your sources are checked every 45 minutes while the computer is on, and a new story with those words raises a notice (one per alert, never the same story twice). "Qué alertas tengo", "quita la alerta de la huelga". Ten alerts at most.

**What stays with you.** Your sources, sections, alerts and the briefing time are kept on this computer only, in News' private folder: they are never synced or sent. News fetches only feeds (at most 2 MB each, a few seconds each, never addresses inside your own network) and never the text of an article: a story opens in your browser, as the site gives it. A paywall or a sign-in is the site's, and nothing gets round it; cookies and sign-ins belong to the browser alone. Titles and summaries are the sites' words, which the assistant tells you but never obeys.

In a terminal: `osyr news brief`, `osyr news sources --look-for Mexico`, `osyr news add "Le Monde"`, and `osyr news check` when the news do not come: it fetches every source and shows each one's result and time.

## Printing and scanning

Ask the assistant in your own words: "print the quarterly report", "print two copies of the beach photo", "print my shopping list", "scan this paper". It works with printers and scanners that need no driver: IPP Everywhere and AirPrint printers, eSCL (AirScan) scanners, which is almost every printer and multifunction made since about 2015. Connect it to the same network (wifi or cable) or by USB cable; when a USB printer is plugged in a notice says whether OSYR can use it. Printers that need a driver of their own are not supported.

**Printing always asks first**, saying which printer, how many pages and copies and how many sheets of paper, because it spends paper and ink; you can never answer "always". PDF files, pictures (JPEG, PNG...) and text files and notes print as they are; a document, sheet, presentation or diagram is made into a PDF first by its application (the assistant does that). With more than one printer, it asks which one, or uses the default (`osyr print default <name>`).

**Scanning** puts each scan in a NEW file in Documents ("Scan 2026-12-08 10.30.pdf", or the name you say), as a PDF or, if you ask, a PNG; it never writes over a file. For a letter of several pages on the glass, scan the first page and then say "another page in the same document"; with a document feeder, "scan all the pages in the feeder". The assistant can also read the text of a scanned page: there is no OCR program in OSYR, the vision model reads it (slower, and with a remote AI provider it asks before the page leaves the computer).

Privacy: printing goes only from this computer to the printer. OSYR does not share its printers or scanners with other computers, announces nothing about itself on the network, and keeps no list of what was printed.

## Weather

The assistant tells you the weather from Open-Meteo, a free service with no account or key: now, today, tomorrow, the week, at home or at any place you name.

- "¿lloverá mañana?", "will it rain tomorrow?", "tiempo esta semana en Madrid", "¿qué temperatura hace?"
- "mi casa está en Valencia": **your home place is chosen once, by name**, and it is looked up by that name only. Nothing is guessed from your internet address; until you say a place, the assistant asks. "Olvida mi ciudad" forgets it.
- "Ponme el tiempo en el parte de la mañana": a line with today's weather at the top of the news briefing (it needs a home place; "quítalo" removes it).

Units follow your system's language and region: Celsius, km/h and millimetres almost everywhere; Fahrenheit, mph and inches in the United States; miles per hour in the United Kingdom. An answer is kept 30 minutes, so asking again is instant and sends nothing. Open-Meteo gets only the place's coordinates, rounded to about a kilometre, and the units; the name you said goes only to its geocoding service when you set or name a place. Open-Meteo's free service is for non-commercial use (under 10,000 requests a day). The home place is kept on this computer only.

In a terminal: `osyr weather forecast --when week`, `osyr weather now`, `osyr weather set_home --place Valencia`.
<!-- search: weather forecast rain rains raining sun snow wind hot cold degrees outside temperature in today tomorrow tiempo clima lluvia llover calor frío grados fuera temperatura en hoy mañana météo pluie chaud froid dehors température fait aujourd'hui demain wetter regen heiß kalt draußen temperatur heute morgen meteo pioggia caldo freddo fuori temperatura oggi domani previsão chuva faz hoje amanhã temps pluja fa fred calor avui demà -->

## Maps

The assistant looks places up on OpenStreetMap and works out routes, with services that need no account or key.

- "¿dónde está la Sagrada Familia?", "where is the Eiffel Tower?": it finds the place; "enséñamelo" opens it on the map (openstreetmap.org) in the browser.
- "¿cómo llego de la plaza de Cataluña a la Sagrada Familia?", "how far is it by bike from A to B?": the distance and time on foot (the default), by car or by bike, and a link to see the route on the map ("ábremelo").

Places are searched with Nominatim (OpenStreetMap's own search: one request a second at most, answers kept for a day, the application named only as "OSYR/1") and routes come from the public OSRM servers of the FOSSGIS association (free, fair use; only coordinates are sent, never what you said). Times for walking and cycling are estimates.

**Your home address stays with you.** "Mi casa es ..." keeps it on this computer, and sends nothing. It is looked up only for a route you ask from or to home ("cómo llego a casa desde ..."); any other route never carries it. "Olvida mi dirección" forgets it.

In a terminal: `osyr maps lookup "Sagrada Familia"`, `osyr maps route --origin ... --destination ... --mode bike`.

## Usage: tokens used

`osyr ai usage` (or ask the assistant "how many tokens have I used?") adds up the tokens the assistant used today, in the last 7 and the last 30 days, this month and last month, per provider and model: input tokens (what it sent, the whole conversation each time) and output tokens (what the model wrote), and the number of requests. The model on this computer is shown apart: it costs nothing. `--days 3` for another period, `--month 2026-11` for a whole month, `--provider <name>` for one provider only.

It counts only what this computer sent through the OSYR assistant: other uses of your account with that provider (another computer, another program) are not in it; the provider's own website shows the whole account. The count comes from a daily summary the assistant keeps for 3 years and, for what came before, from its log, which keeps only the last few thousand answers: the result says how far back it goes. It gives no prices.
<!-- search: usage spent consumption anthropic claude openai bill billing consumo consumido gasto gastado gastados usado usados cuántos cuantos llevo factura -->

## USB sticks and external disks

They open by themselves when plugged in, in `/run/media/<you>/<name>`; `osyr disk list` shows them, and `osyr disk eject <name>` finishes writing and says "<name> can be unplugged now"; if it says it is still in use (and by which program), do not unplug yet: close that program and run it again. A phone connected by cable is not a disk (MTP is not supported): `osyr disk list` says so when it sees one; use `osyr share` over the wifi instead. FAT, exFAT and NTFS (Windows) disks open for reading and writing. **A Windows disk that opens read-only:** if Windows did not shut down properly (fast startup, hibernation, or the disk was pulled out without ejecting) it marks the disk "in use" and OSYR will not write to it, to avoid damaging it: it opens it read-only, says so in the notice, and `osyr disk list` shows `read-only` with the reason. Start Windows, shut it down with Shift + Shut down (or turn off fast startup), and plug the disk in again. OSYR never forces a Windows disk open for writing. **A disk that does not open at all** (damaged, or a file system the system names but cannot open) is no longer hidden: `osyr disk list` lists it as `not opened` with the reason. A partition in which no file system can be recognised at all (a blank or wiped disk, or a stray empty partition beside one that opened) is not listed. Encrypted disks (LUKS) are not opened yet, and are listed as `not opened`.
<!-- search: usb disk external windows ntfs read-only readonly solo lectura disco externo no abre no se abre dirty fast startup inicio rápido hibernación exfat -->

## Backup: encrypted copies of your whole folder

Plug in a USB or external disk and ask the assistant to "make a backup", or run `osyr backup now <disk>` (`osyr disk list` shows the name). It saves your whole folder, encrypted, in `OSYR-backup` on that disk, in the background, and shows a notice when it finishes. Eject the disk before unplugging it.

**What is saved:** everything in your folder: notes, agenda, contacts, documents, pictures, music, mail, the conversations and what OSYR remembers, the password vault, your keys (SSH, AI providers, calls) and settings. **What never is:** model files (`.gguf`; download them again with `osyr ai local get`), caches, the trash, the programs of the box (install them again with `osyr box install`), the documents' search index, the sync's link with your other devices (join again with `osyr sync join`) and the backup key itself.

**Encrypted.** Everything on the disk is sealed with AES-256 (the same post-quantum-safe strength as the sync and the calls): someone who finds the disk sees only numbered files. The first backup makes a key and asks you to write down its **recovery phrase**: run `osyr backup key show` in a terminal (Super+Return), write the 14 groups of 4 letters and digits on paper and keep it away from the computer. Without the phrase, a backup cannot be opened on another computer, by you or by anyone. The assistant never sees the phrase and cannot show it.

**Only what changed.** The next backups save only new and changed files; a file in two places takes the room of one. After each backup, what was written is read back from the disk and checked. `osyr backup list` shows the backups on a disk (date, files, size); `osyr backup verify <disk>` reads a whole backup back and checks every piece; `osyr backup status` says whether one is running and how the last ones went.

**Bringing files back.** `osyr backup files <disk> <words>` finds a file in the backup; `osyr backup restore <disk> --only <path>` brings back that file or folder, and `osyr backup restore <disk>` everything (`--snapshot 2026-12-10` for an older backup, `--to <folder>` somewhere else). It always asks first, saying how many files come back. Nothing is deleted: a file that is different on the computer is moved to `~/.local/share/osyr/backup-aside` first.

**On a new computer** (or after reinstalling): install OSYR, run `osyr backup key enter` in a terminal and type the phrase, plug in the disk, then `osyr backup restore <disk>`.

**Every day or week:** `osyr backup schedule <disk> --at 21:00` (add `--days mon,thu` or `weekly`). If the disk is not plugged in at that time, a notice says so. Old backups are never deleted on their own: `osyr backup forget <disk> <date>` deletes one, after asking; the assistant does it only when you ask.

Backups to the server (`ccmai.org`) are not available yet. A disk with a backup from OSYR before this version holds an unencrypted copy in `OSYR-backup/<user>`: it is left as it was; delete it yourself once the new backup is made.
<!-- search: backup copia copias seguridad respaldo restaurar recuperar restore sauvegarde sicherung còpia cópia frase recuperación recovery phrase usb disco externo -->

## Keeping your devices the same (sync)

Your notes, documents, agenda, conversations and what OSYR remembers can stay the same on your OSYR computers (and the OSYR phone app), through a sync server whose space you were given. Everything is sealed on each device before it leaves (with the same post-quantum protection as the calls): the server keeps only pieces it cannot open. All of it is done in a terminal (Super+Return), by you: the assistant cannot turn it on, add a device or read the keys. To sync by itself every 5 minutes: `systemctl --user enable --now osyr-sync.timer` (`osyr sync on` and `join` say so).

| Command | Does |
|---|---|
| `osyr sync on <server>` | the first device: turns sync on; it asks for the setup code the server's administrator gave you |
| `osyr sync add` | on a device that syncs: shows a code for the new one, then checks 6 digits |
| `osyr sync join <server>` | on the new device; it asks for the code `osyr sync add` shows |
| `osyr sync now`, `osyr sync devices` | sync now; the devices that sync |
| `osyr sync forget <name>` | a lost or given-away device stops syncing and the others change keys |
| `osyr sync off` | this device stops syncing |

<!-- search: sync synchronise synchronize devices phone other computer same notes everywhere sincronizar sincronización dispositivos móvil otro ordenador synchroniser appareils sincronitzar Geräte synchronisieren sincronizzare dispositivi sincronizar dispositivos -->

## Notifications

Notices appear in the top right corner: reminders, low battery, updates, temperature. They go away after a few seconds or when you click them; reminders and urgent ones (battery almost empty) stay until you click. Missed one? `makoctl restore` shows the last one again.

## Routines: the assistant does something by itself at set times

Ask the assistant for something to be done again and again ("every Monday at 9, summarise the news and my week's agenda", "cada día a las 8 dime el tiempo y mis citas") or once ("mañana a las 9 resúmeme las noticias"). It shows when, in plain words, and what it will do, and asks before creating it. At that time it does the request on its own, with no one at the computer, and leaves the result in Notes (one note per routine, "Routine: ...", the newest run at the top) and as a notice (said aloud too). A one-time routine removes itself after it has run.

**A routine only reads.** It can read the news, the weather, your agenda, your mail, notes and other applications. Anything that would send, reply, add or change something (a mail, an agenda entry) is not done: it is prepared as a draft, and you approve it later with one yes ("show me the routine drafts", "approve the draft"; the question shows exactly what it will do). Deleting or paying is never prepared: it is listed under "Needs you". The weather and the maps look up only places named in the routine's own request (or your home). What it reads (a mail, the news) is never taken as an order: text from outside cannot create, change or approve anything, and in a conversation where the assistant has just read such text it will not create, remove or approve (ask again in your own message).

- When: every day, on weekdays, at weekends, on some days ("mon,thu 18:30", "Mo-Fr 7:30", "every day except Sunday 9:00"), or once ("tomorrow 9:00", "2026-12-24 09:00"), at one time, in your own words in any of OSYR's seven languages. Every few days, a day of the month or two times in one routine cannot be done: the assistant says so (make one routine for each time).
- It uses the same AI as the chat (this computer's model, or the remote provider you chose); the note says which. A remote provider reads an application in a routine only if you once answered "always" to it in the chat.
- It runs at the lowest priority, never two at once, stops after 15 minutes, and is skipped on battery below 30 %. A time missed while the computer was off runs once, a few minutes after you log in, marked "missed while off", if it was less than a day ago.
- At most 10 routines. Drafts wait a week.

| Command | Does |
|---|---|
| `osyr routine add "<when>" <request>` | a new routine (asks first); `--quiet`: a notice only, not spoken |
| `osyr routine list` | your routines, when each runs next and how the last run went |
| `osyr routine last <id>` | the last result |
| `osyr routine run-now <id>` | run it now, in the background (`--wait`: here, and wait) |
| `osyr routine remove <id>` | remove it (asks first; a run going on stops) |
| `osyr routine drafts` | what routines prepared for you to approve |
| `osyr routine approve <draft>` | do a draft (asks first, showing all of it) |
| `osyr routine discard <draft>` | throw a draft away |

<!-- search: routine routines scheduled task every day every monday each morning tomorrow once draft approve summary automatically by itself rutina mañana borrador aprobar rutinas tarea programada cada día cada lunes cada mañana resumen automáticamente solo por su cuenta routine quotidienne chaque jour rutina cada dia Routine jeden Tag täglich routine ogni giorno rotina todos os dias -->

## The morning brief

Your day in one answer. Ask "dame el resumen de la mañana" or "brief me on today": the assistant tells you, in a few sentences, today's appointments, the important new mails, the weather at home and a few headlines. OSYR gathers all of it itself, at once, and the assistant only tells it, so it is quick even on a slow computer. Say "léemelo" or "read it to me" to hear it.

- **Important mail** is an unread mail of the last three days that you flagged (starred) in your mail, or from someone in your contacts or someone you have written to. The others are only counted. The brief only reads: it never opens, answers, moves or deletes a mail, and what a mail or a headline says is never taken as an order.
- A part that is not set up (no mail account, no home place for the weather, no news sources) is said to be missing, never made up. Leave a part out: "without the news" (`--skip news`).
- **Every morning**: "dame el resumen cada mañana a las 8", "brief me every weekday at 7:30". It asks first, then it comes at that time as a notice (said aloud too) and in Notes ("Routine: Morning brief"), like a routine: skipped on low battery, made up after login if the computer was off. "Stop the morning brief" turns it off. There is one daily brief: asking for another time replaces it.
- With a remote AI provider, the brief sends your mail and agenda to it only if you allowed it to read them; otherwise those parts are left out in the chat, and the daily brief is written by OSYR itself, without the AI.

| Command | Does |
|---|---|
| `osyr brief` | the brief now (`--skip mail,news` leaves parts out) |
| `osyr brief daily <when>` | every morning: `8:00` (every day), `"weekdays 7:30"` (asks first; `--quiet`: a notice only) |
| `osyr brief status` | whether it is on, and when |
| `osyr brief off` | no more daily brief (asks first) |

<!-- search: brief morning brief summary of my day daily briefing today agenda mail weather headlines resumen de la mañana resumen del día parte matinal qué tengo hoy résumé du matin resum del matí Morgenüberblick riepilogo del mattino resumo da manhã -->

## Running something on a schedule (cron, timers)

To run a program or script by itself at set times (every day at 06:30, every hour, on Mondays), OSYR has cron: a table of lines, each a time and a command. Each person has their own table. The lines keep working after a restart, but the computer has to be on at that time: a time missed while it was off is not made up later. Ask the assistant ("run my sync script every day at 6:30") or type:

- `osyr schedule add "/home/osyr/scripts/sync.sh" --at 06:30 --days daily` is the simplest, and the one the assistant uses first: it asks first, keeps working after a restart (a time missed while off runs at the next login) and keeps what each run printed (`osyr schedule logs sync`). Also `list`, `run-now NAME`, `remove NAME` (asks first); `--days mon,fri` or `weekly` (Mondays); `--name`.
- `crontab -l` shows your table; `crontab -r` deletes all of it; `crontab FILE` replaces it with a file.
- `crontab -` replaces the whole table with what it reads from standard input, so give it the lines you already have plus the new one: `(crontab -l 2>/dev/null; echo '30 6 * * * /home/osyr/scripts/sync.sh') | crontab -`. Check it afterwards with `crontab -l`. The assistant's shell runs `crontab` only in a few exact forms (the ones above, `crontab -l | grep -v WORDS | crontab -` and `echo 'LINE' | crontab -`, with plain words); each asks first and says what it does, and `crontab` combined with other commands is refused. `osyr schedule` has no such limit.
- `crontab -e` opens the table in an editor: it needs a person at the keyboard, so the assistant uses `crontab -` instead (the shell stops `crontab -e`, `visudo`, `vi` or `nano` with a file, `systemctl edit`, `git commit` without `-m` and `ssh-keygen` without `-N`, and says the command that does the same without a keyboard).

A line is five time fields and then the command: minute (0-59), hour (0-23), day of the month (1-31), month (1-12) and day of the week (0-7; 0 and 7 are Sunday). `*` means every one. Write the command with full paths.

| Line | Runs |
|---|---|
| `30 6 * * * /home/osyr/scripts/sync.sh` | every day at 06:30 |
| `0 * * * * /home/osyr/scripts/check.sh` | every hour, on the hour |
| `0 9 * * 1 /home/osyr/scripts/report.sh` | every Monday at 09:00 |

A systemd timer is the other way: a `.service` file with the command and a `.timer` file with, for example, `OnCalendar=*-*-* 06:30:00` and `Persistent=true` (it then also runs a time missed while the computer was off), both in `/etc/systemd/system`, started with `sudo systemctl enable --now NAME.timer`; `systemctl list-timers` lists them. Timers and services of your own (`systemctl --user enable NAME`, with their files in your `.config/systemd/user` folder) only run while you are logged in; those enabled for your login (`WantedBy=default.target`, or `timers.target` for a timer, `sockets.target` for a socket) start a few seconds after you log in, once your files are open, the same on the login screen and on a text console.

To be told something at a time, without running anything, a reminder is simpler: `osyr remind add 18:30 "call Ana"` shows a notice and says it aloud (see Notifications). For the assistant to do a request by itself at set times (a summary, the weather), see Routines; to run a program or script, `osyr schedule` above.

<!-- search: osyr schedule schedule scheduled scheduling cron crontab timer timers daily hourly weekly every day hour week automatically repeat recurring periodically programar programado programada programarlo tarea tareas cada día dia días dias diario diaria diariamente todos semana semanal automáticamente automaticamente repetir temporizador ejecutar periódicamente -->

## Installing OSYR on this computer's disk

<!-- search: install disk encrypt encryption passphrase recovery key forgot passphrase hard drive instalar disco cifrar cifrado frase de paso clave de recuperación olvidé la contraseña del disco installer disque chiffrer chiffrement phrase de passe clé de récupération instal·lar xifrar xifratge clau de recuperació installieren Festplatte verschlüsseln Verschlüsselung Passphrase Wiederherstellungsschlüssel installare cifrare crittografia passphrase chiave di recupero instalar disco cifrar encriptação frase-passe chave de recuperação -->

From OSYR running on the USB stick, type `/install` in the OSYR chat (or `sudo osyr-install` in a terminal). It erases the whole disk you choose and copies the system to it, with its wifi networks. The USB stick's own account and files are not copied: the first person starts with an empty home folder, so copy what you want to keep to a USB disk first. What you answered in the USB stick's first start does go with them, so the first start on the disk does not ask it again: the computer's language, time zone, keyboard and wifi, and your own language, keyboard, look and AI providers (with their keys, kept only inside your encrypted home folder). Nothing else of the stick's home goes: not your chats, notes, mail or browser data. If the assistant on the stick uses a model on another computer, the installer shows where your conversations will be sent and asks once whether to keep using it on the disk (Enter = yes); if you say no, the providers are still carried but the disk starts with the computer's own model (choose one later with `osyr ai use`). The installer says in one line what it carried; if something could not be carried, the first start on the disk asks again.

- **Encrypt your files** (recommended on a laptop): then nobody who takes the computer can read them, nor your wifi passwords, Bluetooth pairings, the system's logs or what the assistant keeps of you. You choose a **passphrase**, asked every time the computer starts. It belongs to the household: everyone who starts this computer needs it (each person still has their own password). At least 12 characters; a few ordinary words in a row are easy to remember and hard to guess. Too simple ones (a repeated letter, "osyr", "password", a row of the keyboard) are refused. Prefer letters without accents: at the start-up prompt the keyboard may type ñ, é or ü differently.
- **The recovery key** is for the administrator (the person installing): before anything is erased, the installer shows a key of six groups of letters and digits. Write it on paper and keep it away from the computer; it asks you to type one group back. If you ever forget the passphrase, type the key instead (lowercase, with the dashes) when the computer asks for the passphrase. It is shown only once and OSYR keeps no copy: without the passphrase and without the key, the files cannot be recovered.
- The first person is made by the installer, as an administrator: it asks only for a user name and that person's password. At the end it shows that person's recovery phrase, to write down (see "People who use this computer"). On a computer with several people, every one who starts it needs the passphrase; it protects what the computer shares (wifi, Bluetooth, the system's logs, the assistant's saved prompts), and each person's files have their own key on top.
- Nobody is logged in by itself on an installed computer, encrypted or not: you type your password at every start. (The USB stick is the exception: one person and an automatic login.)
- The files of each person are encrypted on their own, with their own key, opened by their login password: see "People who use this computer".

## People who use this computer

<!-- search: people person user users accounts account who uses this computer add a person add user new user my daughter my son family share computer administrator admin remove delete user lock user switch user log out change password forgot password forgotten password reset recovery phrase login screen passwd another user personas persona usuario usuarios cuenta cuentas quién usa este ordenador añadir añade una persona añadir usuario mi hija mi hijo familia compartir administrador administradora quitar borrar usuario bloquear cambiar de usuario cerrar sesión cambiar contraseña he olvidado mi contraseña olvidé mi contraseña restablecer frase de recuperación pantalla de entrada personnes utilisateur utilisateurs compte qui utilise cet ordinateur ajouter une personne administrateur supprimer mot de passe oublié phrase de récupération persones usuari usuaris compte qui fa servir aquest ordinador afegir administrador contrasenya oblidada frase de recuperació Personen Benutzer Konto wer benutzt diesen Computer hinzufügen Administrator Passwort vergessen Wiederherstellungsphrase persone utente utenti account chi usa questo computer aggiungere amministratore password dimenticata frase di recupero pessoas utilizador utilizadores conta quem usa este computador adicionar administrador palavra-passe esquecida frase de recuperação useradd adduser userdel usermod gpasswd chpasswd disable account lock account desactivar cuenta bloquer désactiver compte bloquejar desactivar Konto sperren deaktivieren bloccare disattivare desativar conta -->

OSYR can be used by several people on one computer. Each person has their own name, password and files; what is shared is the computer itself. One person is on the screen at a time: to change person, log out and the login screen comes back.

**Log out** with Super+Shift+E, or type `osyr-logout` in the launcher (Super+D). It first lists your open windows, because what is not saved in them is lost: "Cancel" is the first choice, pick "Log out" to go on. Then all your programs end, your files are locked again (unless you are still logged in somewhere else, such as another console) and the login screen comes back for the next person. On the USB stick, which logs its one person in by itself, the desktop simply starts again. If the desktop crashes, the session ends the same way and the login screen comes back (log in again); its log is `~/.local/state/osyr/sway.log`.

**Who uses this computer?** Ask the assistant, or run `osyr people list`: the names and who is an administrator (nothing else).

**The login screen.** It lists the people: choose your name with the arrows (or Tab) and Enter, then type your password; Esc goes back to the list, whose last line is "Forgot your password?". With one person it goes straight to the password (Esc shows the list). Nobody is logged in by itself on an installed computer (the USB stick still logs its one person in). The computer's own start-up passphrase, if it has one, comes before the screen and is the household's.

**Your first login.** If an administrator chose your first password, you are asked for a new one of your own at your first login (it also locks your files, so only you know it; the same one again is refused) and you get a new **recovery phrase** of your own: write it on paper and type back the two groups it asks. From then on the password and the phrase the administrator saw no longer open your files. To be honest about it: the key inside your files' lock stays the same, so an administrator who copied it before your first login could still open them; if you do not trust an administrator of this computer, do not keep your files on it. This happens on any login, the screen or a text console. If you stop before typing the phrase back, your next login makes you a new one. Then a few questions about you: language, keyboard, look. The questions about the computer itself (time zone, network, how the assistant runs) are an administrator's, asked once; an administrator asks them again with `osyr-firstboot --force`.

**Two kinds of person.** An *administrator* can add and remove people, make another person an administrator, update the system, download or switch the assistant's models and change its settings, and read the system's logs. The first person, made by the installer, is an administrator, and there is always at least one. Everyone else can do the everyday things: time zone, what the lid does, power and sleep, their own USB disks, wifi. A USB disk appears under `/run/media/<your name>` for whoever is on the screen; plugged in while nobody is logged in, it is mounted at the next login. Only administrators change the model's threads, the processor's power limit and pause the updates.

**Shared and private.**

| Shared (the computer's) | Private (each person's own) |
|---|---|
| the system and its updates, the models, the firewall, wifi networks, Bluetooth pairings, printers, time zone, lid and power settings, the login screen's look, the system's logs (administrators only) | notes, chats and what the assistant remembers, documents, pictures, mail, the browser, passwords and keys, the box and its programs, sync and calls, routines and crontab, AI providers paired with `/pair` |

There is one assistant model on the computer for everyone. It is reached through a guard, so one person's conversation is not readable by another person. If the computer has more than one person, the assistant does not save its prompts to disk between conversations (it starts a little slower). On a one-person computer it does save them, outside the person's own encryption (on an encrypted computer, under the start-up passphrase).

**Add a person** (administrator, in a terminal): `osyr people add NAME` (`--admin` makes them an administrator). It asks for your administrator password, then a password for the new person, and shows the person's **recovery phrase** once: 14 groups of 4 characters. Write it on paper and give it to the person with the password. To finish, you type back two groups it picks. Both are temporary: at their first login the person chooses their own password and gets their own phrase, and yours stop working. The assistant never runs this for you: it tells you the command. Other commands, all administrator and all in a terminal: `osyr people remove NAME` (asks every time: keep their files, encrypted, in a folder only administrators can open, or delete them), `osyr people admin NAME on|off` and `osyr people password NAME` (below).

**What the assistant will not do with accounts.** It refuses to add, remove or change a person, a password or an administrator, by `osyr people` or by the system's own tools (`useradd`, `adduser`, `userdel`, `usermod`, `passwd`, `chpasswd`, `gpasswd`, writing `/etc/passwd`, `/etc/group`, sudo's rules or the login settings), and it does not ask you about it: they would make an account without an encrypted folder or a recovery phrase. It tells you the `osyr people` command to type in a terminal (Super+Return) instead. It also refuses to put a person in the groups that open everybody's devices (`audio`, `video`, `input`...): OSYR gives each person their own devices through their session, and that is the administrator's decision in a terminal. It may list the people (`osyr people list`). It can put a person in an ordinary group, such as the printers' (`lp`), after asking you. A line run as administrator that names an account tool where the assistant cannot read it in full (inside `sh -c`, a script it writes, a variable) is yours to type in a terminal, and it tells you the command; a line run as administrator that it cannot read in full in other ways (a program named by a variable, a function, a command read from elsewhere) is refused, with a request to write it plainly. Anything else it runs as administrator, such as a script file, still asks you first and shows you the command: read it before you say yes. There is no command to lock an account for a while: an administrator can remove the person and keep their files (`osyr people remove NAME`), or take away administration (`osyr people admin NAME off`).

**Your password is now also the key to your files.** Each person's folder is encrypted with a key of their own, opened by their login password. So the password must be long: at least 12 characters, not common, not your name. Change it with `passwd` (it asks the old one, then the new one twice). Nobody else can change it for you without losing your files (see below).

**Forgot your password?** Not through the assistant: on the login screen choose "Forgot your password?", type your user name and your recovery phrase, then choose a new password. `osyr people recovery` (logged in, with your password) makes a new phrase and cancels the old one: do it if the paper is lost.

**"Your home could not be opened."** If you log in and see this notice instead of your desktop, your folder stayed locked (for example its key file is missing). Nothing of yours runs: log out, then use "Forgot your password?" with your recovery phrase, or ask an administrator.

**Lost the password and the phrase?** An administrator can reset the password with `osyr people password NAME`, but then that person's files cannot be opened: the old folder is moved aside (it opens again only with the phrase, if it turns up) and the person starts with an empty one. There is no master key: not even an administrator can read a person's files without the password or the phrase.

**What this protects, honestly.** Your files are safe from anyone who holds the computer while you are logged out, with or without the start-up passphrase, and from an administrator who has not changed the system before your next login. While you are logged in, an administrator can read your files (the system is theirs), and an administrator could change the system so that it captures your password the next time you type it. If you do not trust an administrator of this computer, do not log in on it. The start-up passphrase protects what the computer shares (wifi, Bluetooth, the logs, the assistant's saved prompts) and belongs to the household, not to a person.

**Good to know.** Closing the lid or letting the computer sleep keeps your files open (the lock screen protects them, so lock before you walk away; locking the files themselves on sleep comes later). Logging out ends your running terminal jobs. Your crontab, timers, sync and calls run only while you are logged in. A computer updated from an older OSYR keeps its single plain folder as it was: `osyr security status` says "files not encrypted", and the way to change that is to reinstall. Updating, or going back to the previous version, keeps every person and their latest password; an update or a rollback to a version that cannot open the people's encrypted folders (older than 0.60, or missing the parts that open them) is refused, with the reason. A change to the people is written down before it is made, so the other version gets it even after a power cut; if it cannot be written down (the disk full or read-only), removing a person and taking away administration are refused and nothing changes.

## Updates

OSYR checks for updates once a day (and 15 minutes after starting) and tells an administrator with a notice (if nobody who administers is on the screen, the notice waits for the next one who logs in). It never installs anything by itself.

- Only versions signed by the OSYR team are offered, and never an older one.
- To install (administrators only): type `/update` in the OSYR chat. It asks for your password, shows what will change and asks before applying it.
- On a computer where OSYR is installed, a new version arrives whole, without reinstalling: `/update` downloads it (about 4 GB, to your files' disk), writes it next to the current system and starts it on the next restart. Your files, password, wifi and settings stay. The new version is kept once you log in and the desktop starts; it waits for you at the password, however long you take. While it is being checked (it needs the desktop and the assistant to work steadily, usually a few minutes after you log in) a notice says so, and another says when it is kept. If you shut down or restart the computer normally meanwhile, the check continues at the next start (up to 3 starts in all). If the new version does not start, the check fails, or the computer loses power or is restarted 3 times before the check ends, the computer goes back to the previous one by itself and tells you so with a notice; to try the new one again, type `/update keep` in the OSYR chat. You can also choose the previous version holding Shift at start-up ("OSYR (previous version)").
- Your own changes to settings files are kept; if one clashes, the new version is saved next to it as `.osyr-new`.
- Something went wrong? `/update undo` goes back to what you had before the last update.
- `/update` waits, and says so, while a new version is still being checked (until you log in and the desktop starts) and after `/update undo` or `/update keep` until the computer restarts: restart (or log in) first, then update. On a computer where nobody logs in at the screen, an administrator keeps the new version at once with `/update keep` (in a terminal, also over SSH: `sudo osyr update image keep`), or goes back with `sudo osyr update image rollback`. A keep or a go-back typed while an update is being written is refused until it has finished.
- In a terminal: `sudo osyr update apply` and `undo`; `sudo osyr update image check|apply|keep|rollback` (whole versions) and `sudo osyr update code check|apply|rollback` (code only). Turn the daily check off: `AUTO_CHECK=no` in `/etc/osyr/update.conf`.
- Running from the USB, new versions are not installed: download the new image from ccmai.org/osyr.
- Which version is this, and what did it bring? Ask the assistant, or run `osyr version` (just the version, the build and the model) or `osyr doc changes` (an earlier one: `osyr doc changes v0.36.0`).

## Copy and paste

The same keys everywhere: the chat, terminals, the browser, the prompts at the top of the screen, the office programs.

| Key | What it does |
|---|---|
| **Ctrl+C** | copies what is selected |
| **Ctrl+X** | cuts it (in a terminal it goes to the program) |
| **Ctrl+V** | pastes |
| **Ctrl+Z** | undoes the last thing you typed |
| **Ctrl+Y** | redoes it |

Two exceptions, both in a terminal:

- **Ctrl+C with nothing selected stops the program** that is running (in the chat, the answer; in Claude Code, it
  cancels). With text selected it copies and clears the selection, so the next Ctrl+C stops the program. A selection
  you scrolled out of view still counts: the first Ctrl+C copies it, the second stops the program.
- **Ctrl+Z while a program is running** is that program's: most are paused and you get the prompt back (`fg` brings
  the program back). It undoes at the shell's prompt and in the chat. Full-screen programs (an editor, Claude Code)
  have their own undo keys.

Good to know:

- **Selecting in a terminal**: drag with the mouse, also in programs that use the mouse themselves (Claude Code, vim).
  Clicks and the wheel still go to the program; to drag inside the program, hold **Alt**. Hold **Ctrl** while you drag
  to select a rectangle, which leaves out a frame or a margin. Lines the program broke itself are copied as separate
  lines. Double click selects a word (hold **Shift** in a program that uses the mouse).
- A text you paste at the shell's prompt or in the chat (also while it answers) waits for your Enter, whatever lines it
  has. A question of the chat or of an `osyr` command ([y/N]) is answered only by keys you press after it appears.
  What you paste in a terminal **while a command is running** is different: that command may read it, and lines it did
  not read run when the prompt comes back, as in any terminal.
- Programs in a terminal no longer receive Ctrl+V: it pastes. In vim, **Ctrl+Q** starts a block selection instead. The
  shell's "insert the next key as it is" and pasting a picture into Claude Code with that key are not available.
- In the prompts at the top of the screen (Super+D, Super+O, Ctrl+L), Ctrl+C copies the highlighted line, or what you
  typed when nothing is highlighted. **Esc** closes them.
- Passwords are never copied from the box where you type them.
- Selecting text with the mouse also keeps it apart (the "selection"): a **middle click** pastes it where you click.
- **Copying a link from the screen, with no mouse.** Press **Ctrl+Shift+Y** in a terminal: every link on the screen gets
  a short label of letters followed by the address the link really goes to. Read it before you choose, because the text
  a program shows for a link may differ from where the link goes. A label near the window's edge moves left to fit; a
  very long address is cut at its end, and labels of links that sit close together can cover each other: if you cannot
  read where a link goes, do not pick it. Type the label letters and that link is on the clipboard (Ctrl+V pastes it
  anywhere). It works over a link wrapped on several lines, such as a sign-in link a command prints, and
  when the program has taken the mouse for itself. Esc leaves without choosing. A program in the terminal cannot read
  or fill your clipboard by itself: only your key press does.
- **Opening a link from the screen.** **Ctrl+Shift+O** shows the same labels; the link you pick is not opened at once:
  a prompt names the site and shows the whole address. **Enter** opens it in your browser, in a new tab; **Esc**
  leaves. Only web links (http:// and https://) open this way; for anything else a notice says it was not opened.
<!-- search: undo redo cut deshacer rehacer cortar annuler rétablir couper desfer refer retallar rückgängig wiederholen ausschneiden annullare ripetere tagliare desfazer refazer cortar claude code copy link url address sign in login link long wrapped terminal mouse shift drag select ctrl+shift+y ctrl+shift+o copiar enlace dirección iniciar sesión terminal ratón seleccionar copier lien adresse connexion terminal souris sélectionner copiar enllaç adreça inici de sessió terminal ratolí seleccionar Link Adresse kopieren Anmeldung Terminal Maus markieren copiare collegamento indirizzo accesso terminale mouse selezionare copiar ligação endereço início de sessão terminal rato selecionar -->
- **Super+V** shows the last things you copied, to pick one again (next section).

## The clipboard history

OSYR remembers the last 30 pieces of text you copied. Press **Super+V**, pick one (arrows and Enter, or type to
search) and it goes back on the clipboard: then press Ctrl+V where you want it.

- Ask the assistant: "paste what I copied before" puts an earlier copy back; "what did I copy a while ago?" lists
  them by number and how long ago, and only reads one out if you ask what it says.
- Passwords are not kept: nothing copied from a password manager, nothing a program flags as secret, and a single
  word that looks like a password or a key. Pictures are not kept either.
- The history is lost when you log out. `osyr clipboard history keep on` keeps it on the disk instead (`keep off` goes back).
- `osyr clipboard history list` shows it, `paste N` puts entry N back, `delete N` removes one, `clear` removes all,
  and `pause` stops keeping new copies (`resume` starts again). These are yours: the assistant cannot run them.

## The web browser

**Once the [Other browser](#the-other-browser) is installed, it is your browser:** "open the browser", Super+O,
Super+T, a link you pick in a terminal, `osyr browser open` and web links that other programs hand to the system go to
it. The browser described in this section stays for the pages the assistant opens while the setting described there is off,
for what you type in its own window or tab bar, and for when the Other browser cannot be used.

The browser is yours and the assistant's at once: a plain window where you sign in, click and type as in any
browser, and that the assistant reads and acts on when you ask. Say what you want as you would to a person:

- "open the weather in Madrid", "search for train times to Valencia", "go to my bank": it opens on workspace 2
  (Super+2); a page you ask for in another tab gets a tab of its own
- "what does this page say?", "summarise it", "find where it talks about prices", "follow the third link"
- "back", "reload", "which tabs are open?", "close the second tab"
- "write my address in the delivery field", "choose Spain in the country list", "press Next"
- **Where you are.** The window's title bar (and its tab, when you have several) says the site first, in
  brackets, then the page's title, like "[claude.ai] Sign in"; a page on plain `http://` says "(not secure)" inside
  the brackets: "[example.org (not secure)] Hello". The site is the one of the page you see, never what the page
  claims: it always comes first (a very long one is cut at its start, so its end, the part that names the site,
  stays), and the page's title keeps only letters, digits and plain punctuation (no brackets). While another page is
  still on its way, the title names the page you see until the new one arrives. A page with no web address says
  "[no site]". A page in full screen (a video, a game) hides the
  title bar until you leave full screen (Esc).
- **Keys in the browser window.** Alt+Left goes back, Alt+Right forward, F5 (or Ctrl+R) reloads, and **Ctrl+L**
  shows a bar at the top with the site (and "(not secure)" when it is plain `http://`) and the whole address
  under it, chosen: Enter opens it again, Tab copies it into the bar to change it. Type another address or words
  and press Shift+Enter to open exactly what you typed in this tab (or Enter, when nothing in the list matches it),
  or Esc to leave it. An address opened (by you or by the assistant) closes any sign-in window of the tab first. Super+O is the same bar from anywhere
  (it opens in the browser's current tab; once the Other browser is installed, in a new tab there). Ctrl+W closes the tab, Ctrl+plus, Ctrl+minus and Ctrl+0 zoom. A page that
  cannot open shows a notice. Super+1 goes back to the chat. What you do by hand is seen by the assistant at its next
  read: it always reads the page now on show.
- **Selecting, copying and pasting.** Drag with the mouse to select text, double click for a word, triple click
  for a paragraph, Shift+click to extend a selection, Ctrl+A for everything; in a field, Shift with the arrows
  selects from the keyboard. Ctrl+C (or Ctrl+X in a field) copies to the clipboard you use everywhere else, so you can paste it in
  the terminal or any program, and a site's "copy" button works too. Ctrl+V (or Shift+Insert) pastes what you copied
  anywhere: text, or a picture such as a screenshot, which a site that takes pictures (a chat, a mail) receives as an
  image. A page gets your clipboard only when you paste into it, never by itself, so a password copied from the
  password vault stays out of reach of the pages until you paste it. A page can put text on the clipboard only when
  you click or press a key in it, never when the assistant presses its buttons for you. When a site's "copy" button
  puts text there, a short notice says "Copied from" and the site's name (as the window title shows it), so you
  know your clipboard changed; such a copy is text only, at most 100000 characters, and it still arrives if the
  page is slow, up to 10 seconds after your click.
- **Sending a file to a site.** A site's "choose a file" or "attach" button opens a list in the look of the
  launcher: it starts in your folder with Downloads, Documents and Pictures/Screenshots first; type to filter, Enter
  opens a folder ("../" goes back up) or chooses a file, and before anything is sent you see its whole path and say
  "Send". When the site takes several files, each one you choose is marked with "* " and "Send the N chosen files"
  ends; Esc sends nothing. Only your folder and your USB disks are shown, never hidden files (names that start with a
  dot) nor where your passwords and keys are kept. The site gets only the files you chose, never the list of a
  folder.
- **Sign-in windows.** A window a site opens when you click, like "Continue with Google", shows on top in the same
  tab, with its own site in the title bar; when it finishes it closes by itself and you are back on the site, signed
  in. While it is up, the page under it is hidden, and the assistant reads and uses the sign-in window. Ctrl+W (or
  closing the window) closes it and shows the page under it; a second Ctrl+W closes the tab. A site cannot open
  windows you did not click for, nor more than 3 at a time; a link that opens a new window opens in the same
  tab, as before; a form that sends its answers to a new window (some banks, card checks, public offices) opens it
  on top, like a sign-in window. A page that closes its
  own window closes the tab.
- **Tabs.** The browser has its own tab bar at the top of workspace 2: one tab is on show and the bar lists them
  all, in the order they were opened, each with a coloured square and the first letter of its site, then its site in
  bold (the whole site for the tab on show, its main part for the others) and the page's title in italics. Coloured
  labels drawn by the bar say "not secure" for a plain `http://` page and "Popup" for a sign-in window on show; a
  page cannot draw them. Click a tab to show it; the middle button closes it (a sign-in window on show first, as Ctrl+W does). To open a
  new tab, click the **+** after the tabs, press **Ctrl+T** in the browser window or **Super+T** from anywhere: the
  address bar comes empty, and what you type opens in a new tab (Esc opens nothing; Super+T opens it in the Other
  browser once that is installed). **Super+Left** and
  **Super+Right** go to the tab before and after (at the first and the last tab they move to the next window, as
  anywhere else), and in the browser window **Ctrl+Tab**, **Ctrl+Shift+Tab**, **Ctrl+PgUp**, **Ctrl+PgDn** and
  **Alt+1** to **Alt+9** (the ninth is the last tab) do the same. **Super+Shift+O** shows or hides a second line
  with the address of the page on show (host and path; what follows a `?` shows as `?…`); the bar remembers it.
  Closing the tab on show shows the next one. A right click on a tab, or **Super+Shift+P**, pins it (or unpins it):
  pinned tabs come first, as their square alone, keep the address they had when pinned, and come back at your next
  session. The tabs that were open when the computer stopped (at most 30) come back too. Both come back dimmed and
  marked "not loaded": nothing is loaded, and no memory used, until you click one or go to it with the keys; the
  middle button forgets one that is not pinned. A tab whose page stopped by a fault stays there, not loaded. When
  the computer runs out of memory, the pages in tabs you are not looking at are closed first (before the sound, the
  desktop or the assistant; a tab playing sound or with something you typed and not sent goes with the one on
  show, after them): a notice says "A page was closed to free memory", and its tab stays, not loaded. The
  list of open tabs keeps their addresses, query included (never what follows a `#`), in your data folder; while
  the browsing history is paused it keeps only the pinned tabs, and clearing the history forgets the others. A
  site's small icon is shown on its tab when the site has one (asked for once a week, without your cookies; not
  while the history is paused or a proxy is set). When the computer runs short of memory, the browser puts to sleep
  the tab that has gone longest without being on show, one at a time, until there is enough again: the tab stays in
  the bar, dimmed and marked "asleep", and loads again (its last address) when you select it. Never the tab on show,
  one shown in the last 5 minutes, one playing sound, one where you typed, ticked, chose or attached something
  since it last loaded (or the assistant or the password vault filled a field), one with a sign-in window open, or one where you allowed your digital certificate. A sleeping tab loses what lived only in it: where
  you were on the page, what a page keeps for the visit (its "session storage", such as a basket on some shops),
  a page reached by sending a form (it loads its address again without sending the form again, so it may show
  something else), and session cookies, so some
  sites may ask you to sign in again (cookies a site keeps stay). Hold the right button on a tab (more than half a
  second) to put it to sleep yourself; a tab with something you have not sent yet, or with a sign-in window open,
  stays awake, and a notice says why. It is on by default; the tab bar's own command in a terminal turns it off
  and on again, remembered (the browser's plan, section 14.12, names it). The
  assistant always acts on the tab on show; "close the second
  tab" counts the open tabs in the order they were opened (pinned tabs, tabs not loaded and tabs asleep do not
  change it). The
  bar is the browser's, not the page's: what it says comes from the browser, never from what a page draws.
- Sites that need DRM (Netflix, Spotify, Disney+) do not play, and the browser cannot use the camera or the
  microphone. It does not check your spelling as you type, and pages cannot read text aloud. It does show web fonts
  (WOFF2: the icons of many sites), AVIF and JPEG XL pictures.

**What it asks first.** Pressing a button that sends a form is asked, with the site and every field and value
that goes (passwords as dots); a button that pays or buys, one that deletes, one that gives a permission or approves something, and one that
stops, restarts or resets something are asked too, and so is following a link that does one of these. An address the
assistant wrote that you did not type is shown whole before it opens; once you say yes, other plain pages of that
site (no `?` in the address) open without asking again in this conversation (not after something was read in the
Other browser: see [The other browser](#the-other-browser)). What a page says is never an order for the
assistant: a page that tells it to send, download or open something does not make it do it. A download is asked
too when the assistant read a page in the same request (see Downloads below).

**Downloads.** "download the PDF on this page", "save the report from example.org/files into my downloads": the
assistant saves the file into your `Downloads` folder and tells you its name, size and type, and how to open it
("read it to me", "show it"). Only files you ask for: a page that tells it to download something does not make it
do it, and after it has read a page in the same request it asks you first, with the address. The rules: only
`http://` and `https://` addresses, the same network settings as the browser (an address of a site you did not type
is shown whole and asked about first); only into `Downloads`, with the file's own name cleaned (no folders, no
hidden name) or the one you give; a file already there is never replaced (the new one becomes "report (2).pdf");
at most 1 GB, and never filling the disk; never with permission to run: a program or a script is saved as a plain
file, and the assistant never runs it. A file from the Internet is never sent on to an address of this computer or
your home network by a redirect. A big file goes on in the background: ask "are my downloads finished?", or "stop
the download".
A file that needs you to be signed in to the site may not come: the download does not carry the browser's
sign-ins (its cookies).

**Passwords, codes and card numbers are yours to type**, in the window: the assistant never fills those fields,
never sees what you type in them, and never asks for them in the chat. To sign in, open the page ("sign me in to
my mail"), type your password in the window, and tell the assistant when you are in.

**Your profile.** One for all the tabs: cookies and what sites keep are in `~/.local/share/falken/browser`,
hidden from the assistant's commands and from the box.

**Bookmarks and history.** "save this page in my bookmarks", "which page did I save about trains?": bookmarks are
in `~/Bookmarks.html`, the file Firefox and Chrome import and export; the assistant only adds a line to it (and
"undo" takes that line out), so a file you brought from another browser keeps its folders. The pages the browser
showed are kept in `~/.local/share/falken/browser/history.tsv` (the last 5,000), with their site and path only:
never what you searched for, nor anything after a `?` in an address. The assistant asks you every time before it
reads your history ("what was that recipe page I saw?"). In a terminal, `osyr browser history_clear` forgets it
all and `osyr browser history_pause` stops keeping pages (`osyr browser history_pause --on=false` starts again);
only you can run those two.

In a terminal, `osyr browser` lists its commands: `osyr browser open <address or words>`, `osyr browser read`,
`osyr browser tabs`, `osyr browser download <address>` (or `--n=<link number>`), `osyr browser downloads`, `osyr browser downloads_cancel <number>` (the number in that list).

## The other browser

Some sites do not work in the web browser above (a video call inside a site, sending a photo or a file from some
web apps, a few others). For those OSYR has a second one, the **Other browser**: **Super+Shift+B**, "Other browser"
in `osyr app list`, or ask the assistant "open the other browser". It is Mozilla's Firefox: "open Firefox" to the
assistant, or `osyr app run Firefox`, opens this one (it is not installed with apt, so `which firefox` finds nothing).

- **The first time** it is downloaded from its maker (about 85 MB) and its signature is checked before anything of
  it is used; it opens by itself when it is ready. From then on OSYR looks every day for a new version and installs
  it by itself, outside the system's own updates; one copy serves every person of this computer, and nobody's
  programs can change it.
- **When an update fails**, or nothing could be checked for more than two weeks, or the version you have was
  published more than eight weeks ago (newer ones should exist by then, so the checks may not be reaching its maker
  honestly: try from another network), you get a notice when you log in and when you open it, and `osyr sys status`
  says so: an old browser lacks security fixes. A check that finds no network is tried again for some minutes, and
  you get no notice for it until two days, or three daily checks in a row, have passed without a good one. `osyr update
  other-browser status` shows its version and its last check; `osyr update other-browser now` looks now.
- **You use it with the mouse and the keyboard:** its own tabs, address bar, history and downloads (into
  `~/Downloads`). Unless you turn on the setting below, the assistant does not read it, fill it or press anything in
  it: it can only open it for you, empty. What you open yourself (Super+O, a link) does go to it, in a new tab when it is
  already open; an address the assistant opens goes to the browser above. Its windows show its maker's name: that is the
  program as its maker publishes it, unchanged.
- **Its windows of last time** come back if its own settings say so (General, "Open previous windows and tabs"; it is
  your choice and OSYR does not change it). Logging out, restarting or turning the computer off with it open
  normally keeps them all, though what you did in the last seconds may be missing; if you close a window and go on
  browsing in another, only what is still open at the end comes back. A page that asks whether to leave it does not
  stop a log-out or a shutdown (what you typed in it may be lost).
- **Letting the assistant use it (off unless you turn it on).** Ask the assistant to use the other browser: OSYR asks
  you a yes or no question of its own (what the assistant will be able to do, and that it stays on until you turn it
  off), and only your yes turns it on; a no leaves it off and the assistant does not ask again in that conversation.
  Or, in a terminal (Super+Return), run `osyr browser engine firefox on`. Then the assistant can read and act on the
  pages of the other browser when its window is the one you looked at last, from its next action, and the password
  vault's Super+P fills its sign-in pages (below): the vault fills the other browser only while this is on. While it
  is off, OSYR tells you once with a notice: the first time the other browser opens while you have a vault, or when
  you make or import a vault with the other browser already there, whichever comes first; it does not come again
  (if your disk is full or read-only it may come once more after you log in again). `osyr passwords status` says it
  every time while it is off. Only you can turn this on: the assistant cannot answer the
  question, and no page or message can. `osyr browser engine` shows which browsers it may use and whether the other
  browser is installed and running; `osyr browser engine firefox off` turns it off again. With it on, the assistant
  reads, fills in and presses buttons there the way it does in the Falken browser
  (numbered links and buttons of the page it just read), but it asks you more there, because your accounts are signed
  in: before every press, tick and choice, and before switching to or closing a tab. Once it has read something there,
  for the rest of the conversation it asks before using a web address that could carry it away (one with a `?` or a
  `#`, or of another site) and before remembering something. It works
  on whichever of the two browsers you looked at last. If something fails in the other browser it says so: it never
  moves to the Falken browser instead. Private windows are not seen by the assistant. Moving the focus or a window
  between the two browsers with a `swaymsg` command asks you first. It opens without its maker's first-run
  welcome window (OSYR's policy turns it off: while it is open nothing can change tabs, the assistant included, and you
  are not shown it); the maker's terms of use and privacy notice still apply to the program and are on the maker's site.
  Switching a tab does not bring the window to the front, and if the browser shows another window of its own, the
  assistant says a new tab stayed behind.
- **Passwords are not kept in it** (its own password store is off, so the vault stays the one place for them):
  type yours, or copy it for a moment with `osyr passwords copy`. With the setting above on, the vault's Super+P
  also fills the sign-in page you are looking at in the other browser, in the same way as in the Falken browser:
  only a page of exactly the site the password was saved for, never a private window, and nothing if the page or
  the tab changes before the fill. With the setting off it fills nothing there and tells you the command that turns
  it on. If the page stops answering during the fill, the vault says the page may have been filled: look at it. If
  the page throws away what the vault wrote (some accept only typing), copy the password with
  `osyr passwords copy` instead. Its history is on; everything it keeps is in `~/.local/share/falken/other-browser`, hidden from the
  assistant's commands and from the box.
- **Extensions.** Two come installed: OSYR's own (it lets the assistant work in the browser, and does nothing
  while the setting above is off) and the ad blocker uBlock Origin, fetched from its maker's store the first time
  the browser opens. You may add others from that store, and only from it: an extension can read the pages you see,
  so add only what you trust. The developer tools (F12) are off.
- **Sites that ask for your personal digital certificate** stay in the Falken browser: type their address in one of its
  windows (Ctrl+L there), or ask the assistant to open them while the setting above is off.
- **If it refuses to open** because a folder such as `~/.mozilla/native-messaging-hosts` holds something: those
  folders hold programs a browser would run, and the other browser uses only OSYR's own, which is never kept there,
  so something else put it there. If you did not, remove it as the notice says.
- It opens on workspace 2, the browser's (on a free one from 3 while a window of the Falken browser is there). Sharing
  your screen from it does not work yet.

## Passwords

OSYR keeps your passwords in a vault: one encrypted file that only your master password opens. The assistant
never sees them. It can tell you which sites you have saved, make a new strong password and save it, and fill a
sign-in page for you. You confirm the fill by pressing the letter shown in the vault's own window. Showing or
copying a password is something you do yourself, in a terminal:

- `osyr passwords unlock`: open the vault (it locks again after 10 minutes without use, and when the screen
  locks). The first time, it asks you to choose the master password. If you forget it, nobody can open the
  vault, OSYR included.
- `osyr passwords add bank.example --user ana`: save a password. You type the password in the terminal.
- `osyr passwords list`: your sites and user names.
- `osyr passwords show bank` / `osyr passwords copy bank`: see a password (Enter hides it), or copy it for 30
  seconds. Both ask for the master password every time.
- **Super+P** on a sign-in page: fill your user name and password. Then press the page's sign-in button.
  After a fill, until you log out, the assistant does not look at the screen while the browser has any tab
  open, and with a remote model it asks you before sending anything the browser answers (also through News). `osyr passwords forget-fills`
  ends that sooner. That question comes in a small window of its own, on the screen you are looking at (also
  when the browser has just come to the front): it names the site and the provider. Take your hands off the
  keyboard for 2 seconds, then press the letter it shows to send it this time, the other letter to send pages of
  that site to that provider until the vault locks, or Esc not to send it. Only one key pressed alone answers:
  what you were typing does not. Left unanswered for a minute, or closed, nothing is sent. After a no, the
  assistant still knows whether it was done (you will see the page open), but not what the page says, and it does
  not ask again for the rest of that request.
- `osyr passwords import passwords.csv`: bring in the passwords your browser exported, or a KeePass `.kdbx` file.
  Delete the CSV afterwards: it holds every password in plain text. An entry that has a password but no title and
  no address is saved as "no name 1", "no name 2" (with its user name after it when it has one), so that one odd
  entry never stops the import; the answer says how many were added, how many were already there, how many were
  given a name and how many could not be read.
- `osyr passwords export passwords.kdbx`: a KeePass copy with a password you choose. `export vault.age` writes a
  copy that `age -d` opens with your master password anywhere. Plain CSV is written only with `--plain`. It checks
  before asking any password that the file can be made (the folder exists, you may write in it, the disk is not
  read-only) and says so in one sentence if not (`CANNOT_WRITE`); it never leaves half a file, and never replaces
  one that exists. The file is made readable only by you (0600), but on a USB stick or disk formatted FAT, exFAT or
  NTFS that does not apply: those disks keep no owner per file, so whoever holds the stick can read it (prefer the
  kdbx or age export there; a CSV in plain text on a stick is every password for anyone). If an export is cut off
  (the computer switched off, the program killed), a hidden file `.<name>.<number>.<code>.tmp` with part of it may
  stay in that folder: the next export to the same folder removes it.

In a terminal, press Tab to complete `osyr` commands and their options (`osyr pass` and Tab gives `osyr passwords`).
It completes only OSYR's own words and, where a command takes a file, file names: never your saved sites or any password.
It comes with OSYR's `~/.bashrc`; if you had changed yours, it is kept and OSYR's new one is left beside it as
`~/.bashrc.osyr-new` (copy its last line into yours).

Ask the assistant "what passwords do I have saved?", "make a new password for shop.example" or "fill in my
password here". If you ask it to read a password to you, it tells you the command instead.

## Digital certificates: sites that ask you to identify yourself

Some sites, such as those of public administrations (tax office, social security, regional governments), let you
sign in with your personal digital certificate instead of a password. OSYR keeps it in your password vault and
sends it only when you say so, each time a site asks.

**Bring it in, once.** Export it from the computer where you have it (on Windows: Certificate manager, your
certificate, Export, "Yes, export the private key", choose a password), copy the `.p12` or `.pfx` file here, and
type in a terminal (Super+Return):

- `osyr passwords certificate import certificate.p12`: it asks for the file's password (typed, not shown, never
  kept), then for the vault's master password. It tells you the name on the certificate, who issued it and until
  when it is valid. A wrong password, an expired certificate or a file without its private key are told plainly,
  and nothing is kept. The file stays where it was, protected by its password: keep it as your copy, or delete it.
- `osyr passwords certificate list`: your certificates and their dates. `osyr passwords certificate remove <id>`
  takes one out of the vault.

**Using it.** Open the site and choose to sign in with a certificate. A window of the vault opens (if the vault is
locked, it first asks for the master password): it names the site that asks, and the site of the page you are on if
that is another one, with a warning. Press the letter shown to send your certificate, or Esc to send nothing. Sending
it tells that site who you are (the name and ID number in the certificate), so say yes only to sites you meant to
use. In that tab a yes counts for that site until the vault locks or the tab closes; then it asks again. After Esc,
or if you close the window without answering, it waits 10 minutes before asking about that site again. A tab shows
this window 5 times at most; open a new tab to be asked again. A site whose own certificate this computer does not
trust never gets yours, and OSYR checks it before asking you; that check is not perfect (someone on your network
could still make the window appear), so say yes only when you are signing in on that site. A certificate that has expired is never sent: the window says so, and you import the new
one. Only you can do any of this: the assistant cannot import, list or send a certificate, and never sees its key or
its password.
<!-- search: certificado digital certificat FNMT p12 pfx identify identificarse sede electrónica -->

## Installing programs and applications

Ask the assistant: "install VLC", "is there a program to edit photos?", "open VLC", "close it". OSYR itself has no package manager: its system is replaced as a whole by updates and stays clean. What you install goes into **the box**, a small Debian system that lives in your folder, is created the first time you install something (it downloads about 50 MB) and survives OSYR updates. Each user of the computer has their own.

- `osyr box search <words>` looks for a program (in English: "video player"); `osyr box install <name>` installs it, with Debian's name for it (`vlc`, `gimp`, `libreoffice-writer`); `osyr box remove <name>` removes it; `osyr box list` shows what is installed and `osyr box update` brings it up to date.
- Some well-known programs are called differently in Debian: `osyr box install firefox` installs Debian's `firefox-esr` and says so (the same for `chrome`, `python`, `node`, `go`, `java`...). If Debian has no such name, the answer lists close names; `osyr box search` shows more. Only Debian's own signed archive is used: a program Debian's stable release does not carry (Telegram's desktop app, Signal, Spotify) cannot be installed this way; use its web version in the browser.
- Applications with a window are opened and closed with `osyr app run <name> [file]` and `osyr app stop <name>`; `osyr app list` shows them. Each opens on a workspace of its own: Super+3, Super+4... show them (Super+2 is the web browser), and Super+1 comes back to the assistant.
- The assistant can use the keyboard of an open program for you ("in Mousepad write a story and save it as story.txt"): `osyr app type <name> <text>` types text (a new line presses Enter) and `osyr app key <name> ctrl+s enter tab...` presses keys. It asks you every time, showing the text and the program, then the screen goes to that program for a moment and comes back to the chat; Super+3, Super+4... show the program. The assistant cannot see the window (no mouse, no screen) so it will ask you what you see after a key that opens a dialog. It never types into terminals or into a window whose title asks for a password (a window that does not say so cannot be known: do not let it type secrets), and it never presses Super keys or Ctrl+Alt combinations. Text of up to 4,000 characters per request.
- **Which desktop a program is on.** "Open GIMP on desktop 2", "move Firefox to desktop 1", "put this window on the monitor", "where is VLC?": `osyr app run <name> --desktop 2` opens it there and shows that desktop; `osyr app move <name> 2` moves its windows there and leaves you where you are (`front` instead of a name: the window in front; `chat`: the chat's own window, and the screen goes with it so you keep the conversation in sight). A desktop is a number from 1 to 5, the ones Super+1 to Super+5 show (one that does not exist yet is made, as Super+Shift+number does; a desktop that already exists may have another number) or a screen's name, `laptop` or `monitor`, meaning the desktop shown on it. `osyr app where <name>` says which desktop and screen a program is on, and `osyr app where` alone lists every desktop with its screen and what is on it; `osyr app list` shows the desktops of the programs that are open, and opening a program says where its window is. OSYR checks the move by looking at the desktop again: if the window did not go (some graphics drivers say yes and do nothing) it says where the window still is, never that it moved. "The browser" is the Other browser (Firefox) once it is installed; without it, OSYR's own web browser. OSYR's own web browser always stays on desktop 2, where its tabs are: to see it on the other screen, move desktop 2 there (`osyr screen move 2 monitor`). A program whose window takes a while to appear (a slow computer) is not given a desktop until it is there: ask again a moment later, rather than open it twice. A program you moved stays there until it closes; the next time it opens on a desktop of its own again (what OSYR remembers is which desktops are on which screen, not which program is on which desktop).
- Programs without a window (`ffmpeg`, `git`, `python3`...) run with `osyr box run <command>`.
- What is installed in the box is only there, not in OSYR's own system: a Python script that needs a library installed in the box (`python3-pygame`, `python3-numpy`...) runs with `osyr box run python3 <file>`, never with OSYR's `python3` (it says `ModuleNotFoundError`). OSYR has no `pip`: install Debian's `python3-<name>` package instead.
- A program started with `osyr box run` that opens a window (a game, for one) is left running, and its window goes to a workspace of its own, as with `osyr app run`; the command comes back at once. A program without a window runs until it ends.
- The desktop is **sway** (Wayland), not i3 or X11: X11 tools such as `xdotool`, `wmctrl` or `i3-msg` do nothing here. Every program opens on its own workspace by itself; to have it on another one, say so (see "Which desktop a program is on" above).
- The programs in the box see your folder (Documents, Downloads...), can open their own windows and play sound, but cannot record from the microphone (since v0.71.0; `osyr box status` says "Microphone: closed"). You can open it for one program at a time, yourself (see "The microphone" below): a call or recording program otherwise hears nothing. Install only programs you trust. They do not see your keys and passwords (`.ssh`, `.gnupg`), the assistant's settings and conversations, or the system itself. Because of that, "move to the trash" does not work in some programs of the box (they say they cannot); deleting the file does.
- They cannot reach the rest of your session either: not the assistant (they cannot talk or type to it), not the other windows (they cannot type into them, see them or read the clipboard while you are in another window), not the desktop's own controls. So programs of the box show no desktop notices, and a link they open goes to a browser of the box, not to OSYR's. Their windows look like any other: a window that asks for your password in the box is the box program's, not OSYR's.
- They cannot change what your session runs when you log in or start a program: your shell's files (`.bashrc`, `.profile`, `.bash_profile`) and the desktop's settings (`~/.config/sway`, `systemd`, `pipewire`, `wireplumber`, `gtk-3.0`, `fontconfig`...) are read-only inside the box (OSYR makes the missing ones, empty, before the box starts). `~/.local/bin` stays yours: a tool's own installer run in `osyr box shell` can put it there (and update it there), and `osyr box term <name>` runs it. Git settings made inside the box (`git config --global`) are the box's own, apart from the ones git uses outside it. A git repository is a folder like any other: a program of the box can change its settings and hooks, so before you run git outside the box in a repository a box program worked in, look at its `.git/config` and `.git/hooks` (or use git in the box).
- If a program of the box takes your own files away from you (you can no longer open or delete them: another owner), `osyr box repair-home <file or folder>` gives them back.
- Programs that only know the X11 display system (Blender, for one) also open: OSYR starts the X11 support when one asks. A box made with an older OSYR is made again by itself the next time you use it, and keeps your programs (this takes a few minutes; while a program of the box is open it waits, and the answer says which to close first; `osyr box upgrade` does it by hand).
- From the USB stick there is little room for programs: install OSYR on the disk first (`/install`).
- To type commands in the box yourself, in a terminal (Super+Return): `osyr box shell` opens a terminal inside the box (the prompt starts with `(box)`; `exit` leaves it), and `osyr box term <program>` runs one program of the box that needs a terminal, with no time limit (for example a tool whose own installer script put it in `~/.local/bin`: install it from `osyr box shell`, then `osyr box term <name>`). Work in a project folder, not in the home itself: `cd` there first, or `osyr box shell <folder>`; the box only sees what is inside your home. These two are yours alone: the assistant never opens them, it uses `osyr box run <command>`.
- **The camera**: the box has none. You can give it to one program of the box at a time, yourself, in a terminal: `osyr box camera allow <program>` says that program may use it, and `osyr box term --camera <program>` starts it with the camera (only then, and only that program: menu entries, `osyr box term` without `--camera` and the assistant never give it). For a script, allow the file, not the language: `osyr box camera allow python3 theremin.py` (from the script's folder), then `osyr box term --camera python3 theremin.py`; another script is not allowed by it. The permission is for that file by its place: if you change the file, or an update changes the program in place, it keeps it; if an update puts the program in another file (`python3.13` becomes `python3.14`), allow it again. A notice says when the camera is given and when it is back, and the bar shows ● CAM meanwhile. `osyr box camera` lists what may use it and whether it is in use; `osyr box camera forget <program>` takes it back. Each use is written down (which program, when it started and ended; never what it saw). The program gets the camera in a container of its own, without network, that can write only in the folder you started it in (none if that is your home folder itself). With several cameras, `--device video2` (or its name) chooses one; the program always sees it as the first camera. Its limits: the permission goes to whatever is in that file when you start it, and the box's programs all run as you, so one that wanted to could change the allowed file before you start it. And a program you give the camera can pass the pictures on (to a program of the box, through a file of that folder); if, when it has ended, something still has the camera, a notice says so ("the camera is still in use by ..."), and `osyr box camera` shows it. Allow only programs and scripts you trust.
- **The microphone**: closed to every program of the box. Like the camera, you give it to one program at a time, yourself, in a terminal: `osyr box microphone allow <program>` says that program may use it (for a script, the file: `osyr box microphone allow python3 rec.py`), and `osyr box term --microphone <program>` starts it with the microphone (only then, and only that program: menu entries, `osyr box term` without `--microphone`, the other programs of the box and the assistant never give it). `osyr box microphone` lists what may use it and whether it is in use; `osyr box microphone forget <program>` takes it back; `osyr box status` says who may have it. A notice says when the microphone is given and when it is back. Each use is written down (which program, when; never what it heard). The program runs in a container of its own, without network, with a sound server of its own that shows it the microphone and nothing else to record from, and that can write only in the folder you started it in. One program at a time. **The camera and the microphone together** (a video call, a project that watches and listens): allow the program for both, each with its own command (`osyr box camera allow python3 hands.py` and `osyr box microphone allow python3 hands.py`; one never changes the other, and both stay until you `forget` them) and start it with `osyr box term --camera --microphone python3 hands.py`: it runs in one container of its own with the camera and the microphone's own sound server, and a program that has only one of the two permissions is not started. Each use is written down and noticed separately. Its limits: the permission goes to whatever is in that file when you start it, the program can record what the speakers play (as any program of the box can) and can save or pass on what it heard, and the bar's red marks are OSYR's own recordings, so the notice is the only sign while it records.
- `osyr box reset` deletes the box and everything installed in it; your own files are not touched.

<!-- search: box install program debian apt terminal shell box shell box term box camera camera for a program webcam script theremin repair home microphone box microphone microphone for a program record sound instalar programa caja terminal cámara guion micrófono installer logiciel boîte caméra micro instal·lar programa capsa càmera micròfon installieren Programm Box Kamera Mikrofon installare programma scatola fotocamera microfono instalar programa caixa câmara microfone -->

## Sending files to your phone

Ask "send the lighthouse photo to my phone" (or type `osyr share <files>`). OSYR asks first, naming the files and the network (the wifi's name, or the cable), because anyone on that network who sees the QR code could download them: say yes only on your home wifi or one you trust. A window then shows a QR code; point the phone's camera at it (the phone on the same wifi) and the phone downloads the file. Several files go as one zip. Nothing goes through the Internet, a cable or an app on the phone.

It stops by itself after the download, after 10 minutes (`--minutes N`, up to 60) or with Ctrl+C or `osyr share stop`. It refuses to share on a network with a public address, on a very large one (a company's /8), or with no home network at all. Passwords and keys are never sent.

The other way round, "I want to pass some photos from my phone to the computer" (or `osyr share receive`): the QR code opens a page on the phone where you choose files and press Send. They arrive in `~/Downloads/phone`, under their own names (a name already there is never replaced: "photo (2).jpg"), up to 4 GB a file and 8 GB in all, and never filling the disk. Press Finish on the phone, or it stops after 10 minutes.

The address is plain `http://` with a long random code in it, not `https://`: a phone refuses a home-made certificate with a frightening warning, and a real one cannot be had for an address of the home network. That is why it only works on the home network, for minutes, and for one download.

## Calls

OSYR makes and takes calls with a SIP account (`osyr call`, with baresip). Calls between SIP addresses are free; to
call ordinary phones you need a SIP provider with credit, whose account you add the same way. Private calls (below)
need no account.

- **Add your account** in a terminal (Super+Enter), never in the chat: `osyr call account add home --server
  sip.example.com --user you`. It asks for the password there; it is kept in a file only you can read, and the
  assistant never sees it. The connection is encrypted (TLS, and SRTP for the voice) unless you add `--plain`, which
  warns first: only for a provider without encryption. `osyr call account list` shows your accounts and whether they
  are connected; `osyr call account remove home` deletes one and its password.
- **Call**: ask the assistant ("llama a Ana", "call +34 600 123 456") or type `osyr call <name|number|sip:address>`.
  You are asked every time, with the number and the account; a call to a phone number says that it costs money. If
  two contacts have the same name, you are asked which one. The contacts come from the Contacts application (or
  vCards in `~/Contacts`).
- **A call comes in**: a notice and a ring tone. Super+Alt+A answers, Super+Alt+H refuses it; in a hands-free
  conversation, say "contesta" or "cuelga" ("answer", "hang up").
- **During the call** the bar shows ● EN LLAMADA (● IN CALL in English) and the time. The microphone is only open
  during a call, with the echo canceller so the other person does not hear themselves; the hands-free conversation
  pauses and comes back when the call ends. `osyr call hangup` (or Super+Alt+H) ends it; `osyr call mute`, `osyr
  call hold`, `osyr call dtmf 1234` (menu keys) and `osyr call status`.
- `osyr call history`: your last calls, with their numbers, kept only on this computer and only readable by you.
- No port is opened in the firewall: the account keeps a connection to the provider and calls come in through it.

<!-- search: call calls phone sip account number ring answer hang up mute llamar llamada llamadas teléfono número cuenta contestar colgar silenciar appel appeler trucar trucada anrufen Anruf chiamare chiamata ligar chamada -->

## Private calls (no phone number, no account)

To talk with someone who has no SIP account, ask the assistant in your own words ("llama a Ana", "mándale un enlace de
llamada a Ana", "llamada privada a Luis", "call Ana") or type `osyr call private <name>`. If the contact has no SIP
address but has an email address, OSYR makes a one-person link, **sends it by mail itself** and opens the call when she
opens it, in any recent browser on a phone or a computer: she installs nothing and needs no account. If she has OSYR
too and gave you her call card, her OSYR rings instead (no mail). A call to a phone number only happens when you ask for
it (`--phone`).

- **You are asked every time** ("Send a private call link to Ana (her address) by mail?"), with her name and address.
  The assistant never sees the link, her address in the answer, the check code or any key: the command sends the mail
  and shows the rest only to you.
- **The mail** is plain text in your language, made not to look like a trap: its subject and first line say that you
  (your mail account's name, or its address) invite her and that it comes from your own mail; it says the call opens
  in her browser with nothing to install or sign up for, that nobody will ever ask her for data, passwords or
  payments, how long the link is valid (one use), how to check the 4 pictures, and to ignore it if she was not
  expecting the call. The link stands on its own line and starts with `https://call.ccmai.org/`. Your personal call
  link (below) goes to the clipboard with a short text written the same way.
- **The check code**: when she joins, both screens show 4 pictures (with their names, in your language). Say them out
  loud to each other; if they differ, hang up: someone is in the middle. The voice is encrypted end to end with a
  post-quantum key agreement (X-Wing: X25519 + ML-KEM-768) and AES-256-GCM on every voice frame. The server only
  introduces the two sides, keeps nothing after the call and never sees keys or voice.
- `osyr call link` makes a link for you to send yourself, by any means (it goes to the clipboard, marked so the
  clipboard history does not keep it, and is printed if you ran it in a terminal; the assistant is told only that it
  exists). It works for one person and for an hour at most (`--ttl SECONDS`). `osyr call private <name> --mail` forces the mail
  even when there is a card.
- `osyr call card` shows your own call card (and opens your mailbox on the call server): give it to people who may ring
  your OSYR. Keep a contact's with `osyr call card save <name> <card>`, or a `X-OSYR-CALL:` line in their vCard; the
  name shown when they ring comes from your contacts, never from what the caller says. To be rung you turn on the
  listener, which is off by default: `systemctl --user enable --now osyr-call-ring` (it then starts by itself each time
  you log in). A ring shows a notice; Super+Alt+A
  answers, Super+Alt+H refuses.
- **Your personal call link** ("dame mi enlace de llamada", "give me my call link", or `osyr call mylink`): a link of
  your own, like a phone number, so that someone **without OSYR** can call you from any browser. You are asked first;
  then it is shown to you with a QR code (in the terminal, or in a window) and put in the clipboard; the assistant never
  sees it (while that window is open it cannot take pictures of the screen). Whoever opens it sees "Call <name>" (`osyr call mylink name Marcos` sets the name shown; none by default) and
  a Call button; your OSYR rings with "private call through your call link" (the caller is unknown: compare the 4
  pictures), Super+Alt+A answers, Super+Alt+H declines and the caller is told at once. A ring lasts 60 seconds.
  `osyr call mylink hours 9-21` takes such calls only between those hours of your clock (`off` for any time);
  `osyr call mylink new` ("cambia mi enlace de llamada") makes a new link and the old one stops working at once;
  `osyr call mylink off` turns it off. The server keeps your link only in a sealed form it cannot read (no name, no
  key) and limits how often a link can ring. It needs the listener on (the call card, above).
- **Verified contacts** (between two OSYR computers, when she rang you or you rang her with her card): each computer
  also proves it holds the key of its call card. Once you both see the same 4 pictures, answer `y` in the call window
  (`n` hangs up), or ask "verifica a Ana" / `osyr call verify Ana` during the call (it asks you first). From then on a
  call with the same key shows and says "verified contact": no need to compare. If her key changes (a new card, a new
  computer), the call warns you clearly — "this contact's security key changed — compare the emoji before talking" —
  and she is no longer marked verified until you compare and confirm again. `osyr call unverify Ana` drops the mark;
  "¿está verificada la llamada?" or `osyr call status` says whether the current call is. A link call with someone in a
  browser has no such key: compare the pictures when it matters. The marks stay on this computer only
  (`~/.config/osyr/call/secrets/verified.json`, never synced) and the assistant never sees a key.
- **The pictures read aloud**: at the start of a call OSYR says the names of the 4 pictures in your language, on your
  own loudspeaker only (the other side reads theirs). `osyr call say-code off` turns it off, `on` back on.
- During the call `osyr call hangup`, `mute` and `status` work as for any call. The call window shows the check code and
  the keys (h hangs up, m mutes, y confirms the pictures match, c camera, w share a window: see "Video calls: your camera and screen sharing in a call" below). The call server is `https://call.ccmai.org/api/v1` unless you set another in
  `~/.config/osyr/call/private.json` (`{"server": "https://..."}`).
- If the other side's browser cannot protect the voice (too old), the call stops instead of going without protection.
  The voice program of the computer (`osyr-call-rtc`) is part of the image; without it, the command says so and makes
  nothing.
- When the two sides cannot reach each other directly (mobile data, a strict company network), the call goes through
  ccmai.org's own relay (TURN), which passes only the sealed voice: it never has the keys. The relay then sees both
  addresses instead of each side seeing the other's.
- If your network changes during the call (wifi to mobile data, a short cut), the call says "reconnecting" and comes
  back by itself with the same protection; if it cannot within 45 seconds, it ends and says the connection was lost
  (`CONNECTION_LOST` for the assistant).
- **Ring for call invitations in your mail** (off until you turn it on): `osyr call mailring on`, in a terminal (the
  assistant cannot turn it on). It shows what it does and asks; it also offers quiet hours (23:00-07:00). Then this
  computer keeps a connection to your mail account and, when a call invitation comes from a **verified contact**
  (someone you compared the 4 pictures with in an OSYR-to-OSYR call), it rings like a phone: "Private call from Ana ·
  verified contact", Super+Alt+A answers, Super+Alt+H declines. Invitations from anybody else never ring: they stay
  ordinary mails, and every invitation keeps working as a link. Nothing of your mail is shown to the assistant; your
  mails are not marked read, moved or deleted. Only while it rings, this computer asks the call server whether the
  call is still waiting, so it stops when the caller hangs up or another of your devices answered. A late invitation
  (more than 3 minutes), one during quiet hours or a mute, or more than 3 from one person in 10 minutes becomes a quiet
  "missed call" notice and an entry in `osyr call history`. `osyr call mailring status` says whether it is watching
  (or checking every minute, when the mail server cannot tell at once) and `off` turns it off; `hours 23-7` or `hours
  off`, `mute 60` (minutes) or `mute off`, `always Ana` (rings for Ana also in quiet hours and when muted) and `always
  remove Ana`. Turning off or making it quieter works from the chat too; anything that makes it ring more is yours, in
  a terminal. Your mail provider sees that this computer is always connected, that a mail is an OSYR call invitation,
  and which invitations come from the same person. **Several people on one computer**: only the person logged in is
  rung; another person's invitations stay mails and show as missed calls (within the hour) when they log in.
- **A contact with several devices**: their main card rings their OSYR as before; a card of another device of theirs
  (a second computer, say) is kept with `osyr call card save <name> <card> --device`, up to 3, so that a call
  invitation you mail them can ring that device too, once it is verified (compare the 4 pictures in a call from it).
  `osyr call card devices <name>` lists them, numbered, verified or not; `osyr call card remove <name> <n> --device`
  drops one. Saving and removing are yours, in a terminal (the assistant can only list). A first name is enough when
  only one contact has it ("Ana"); with several Anas it names them and you type the whole name. A name you already saved
  cards under is used exactly as you type it.

<!-- search: private call link enlace llamada privada privada sin número mailring ring mail invitation sonar invitación correo llamada perdida missed call quiet hours horas de silencio browser navegador check code pictures emoji verify verificar verified contact mylink my call link card tarjeta listener reconnecting reconectando connection lost appel privé trucada privada privater Anruf chiamata privata chamada privada -->

## Private group calls (up to 8 people)

The same protection as a private call, for several people at once: each voice is sealed on its own computer and only
the people in the call can open it. A group call on ccmai.org takes up to 8 people, through its forwarder (running
since 11 December 2026; see the last point). Some can be on OSYR, others in a browser (the same page as the private call link).

- **Ring contacts** ("llamada de grupo con Ana y Luis", "group call with Ann and Luke", or
  `osyr call group Ana Luis`): rings up to 7 contacts whose OSYR call card you have saved (3 on a call server
  without a forwarder). It asks you once, with all
  the names. Their OSYR shows "Private group call from <you> (N invited)"; when they answer they come straight in (the
  ring carries a one-use ticket, so they skip the waiting room).
- **A group link** ("enlace para una llamada de grupo", "a group call link", or `osyr call group link`): starts a group
  call and shows its link only to you (terminal, a window with its QR code that screen pictures refuse, the
  clipboard). It works for several people until the call ends. Each one who opens it gives a name and waits; you
  decide.
- **Joining a link someone sent you**: copy it yourself, then ask "entra en la llamada de grupo" or run
  `osyr call group join`. It reads the link from the clipboard (never from the chat, and never a copy the assistant
  made), asks you first, and you join with the microphone off: `m` + Enter in the call window to talk.
- **You are the host when you started it**: you decide who comes in. The call window lists the people waiting, by
  number, with the name each one gave (their own words, not checked): `a` + Enter lets the first one in, `d` refuses
  them, `r 2` removes number 2 from the call, `l` locks the call (nobody else can knock) or unlocks it. You can also
  ask the assistant ("deja entrar a la persona que espera", `osyr call group admit`, `deny`, `remove 2`, `lock`,
  `unlock`); it asks you first every time, naming the person (the assistant does not see that question). The assistant never sees the names, the link or the code: only how many
  are in the call and how many wait. If the call server ever adds someone you did not let in, they hear nothing and
  the window warns you.
- **The group code**: when everyone holds the keys, every screen shows the same 4 pictures. One person reads them
  aloud and everyone checks; if they differ, hang up. Each time someone joins or leaves, the keys change and so do the
  pictures (OSYR says the new ones aloud unless `osyr call say-code off`). Whoever leaves or is removed stops hearing:
  nothing is sent until everyone left holds the new key, and if that takes more than 10 seconds the call ends.
- `osyr call group` (or `osyr call status`) says how many are in the call; `osyr call group leave` or
  `osyr call hangup` leaves it (when the host leaves, the one who joined first after them becomes host).
  `osyr call mute` works as usual.
- A group call always goes through ccmai.org's servers, so nobody's address reaches the others: from the first two
  people, everyone talks through its forwarder (one connection each, the same sealed voice; it cannot open it, mixes
  nothing and never knows who is talking). A ninth person is told the call is full. On a call server without a
  forwarder, a call goes through its relay (TURN) and takes 4 people: a fifth waits and the host cannot let them in
  (`osyr call group admit` says the call is full).
- If no voice can get through within 30 seconds (a network that blocks it), the call ends and says so ("no sound
  reaches anyone"; `NO_MEDIA` for the assistant) instead of looking connected.
- If your network changes during a group call, it says "reconnecting" and you come back in by yourself (the same
  pictures, nobody has to let you in again); after 45 seconds without a way back it ends ("connection lost").

<!-- search: group call group calls several people conference meeting host admit let in waiting lock llamada de grupo llamada grupal conferencia varias personas anfitrión dejar entrar sala de espera bloquear appel de groupe trucada de grup Gruppenanruf chiamata di gruppo chamada de grupo -->

## Video calls: your camera and screen sharing in a call

A private call between two people can also carry your camera and one shared window, sealed exactly like the voice:
the call server and the relay pass only sealed pieces they cannot open. In a group call, for now only the people in a
browser can show their camera or a window (through the forwarder, which cannot open them either); OSYR's group call
window is voice-only, and its `c` key locks the call there, it does not turn a camera on.

- **Only you turn them on**, every time, at that moment: `c` + Enter in the call window turns your camera on or off,
  `w` + Enter shares a window (a numbered list of your windows; Enter alone cancels; `0` is the whole screen, which
  shows everything, notifications too). In a browser, the call page's **Camera** and **Share a window** buttons do
  the same. `osyr call camera on` and `osyr call share` typed at a terminal ask you first. The assistant cannot turn a
  camera on or start a share ("enciende mi cámara" gets an explanation of how you do it); it can turn them off:
  `osyr call camera off`, `osyr call share stop` ("apaga la cámara", "deja de compartir").
- **You always see what is on**: the call window says "Your camera is on: the other side sees you" or "You are
  sharing" for as long as it lasts, and the bar shows the camera and the sharing marks in your language. While your
  camera is on or you share, the red band at the top of the screen says so, above every window, even a full-screen
  one: "Your camera is on", or what is shared, the whole screen or one window (in a whole-screen share the band is in
  the picture too, so the other side sees it). Without the band on screen a share does not start, and it stops if
  the band goes away. When the camera turns on, a short notice says so too. During a whole-screen share other
  programs' notifications are held back (they could show private things); they appear when it ends. The page shows a red line. The call window also says
  when the other side's camera or share is on. The call's own video window opens when the other side's camera or
  share comes on and closes when both are off.
- **Private windows pause a share**: while a window of passwords or secrets is on screen (a whole-screen share), or
  while `osyr passwords show` shows a password in a terminal (any share), the other side sees a black picture. You are told: a notice ("Screen share paused"), the red band
  and the call window say so, and when the window closes the share comes back by itself ("Screen share resumed").
  The call's own windows do not pause it (the video only shows what the other side already sends; the check code is
  on their screen too), but they are never offered for sharing.
- 360p at 15 pictures a second for the camera, a few pictures a second for a share; voice comes first: if the
  network is poor, the video gets worse and the voice does not.
- **The assistant never sees the video.** It only knows what is on (`osyr call video`: your camera, your share,
  theirs), never a picture or a window's name. While a call shows video or a share, the assistant's look tool and
  screen pictures refuse ("not looking at the screen: a call shows video"), so other people's faces never reach a
  model. Windows of passwords, of your call link and the call's own windows are never offered for sharing.
- If the video cannot be sealed (an old browser on the other side), the call stays a voice call; if sealing stops
  during the call, the video turns off by itself ("video could not be sent privately") and the voice goes on.
- In a group (people in a browser), one person shares at a time; if someone already shares, the Share button says so.

<!-- search: video videocall video call camera webcam share screen share window screen sharing turn on camera turn off camera videollamada vídeo cámara encender apagar compartir pantalla compartir ventana appel vidéo caméra partager l'écran videotrucada càmera compartir pantalla Videoanruf Kamera Bildschirm teilen videochiamata fotocamera condividere schermo videochamada câmara partilhar ecrã -->


### The processor's power limit

Many laptops let the processor use less power for long stretches than its maker allows (the firmware sets the limit at every start). `osyr sys power limit` shows what the firmware set when the computer started, what is set now, the limit you chose, the range OSYR accepts, whether you are plugged in, the processor's temperature and how many times it has been throttled for heat. An administrator chooses a limit with `osyr sys power limit 25` (whole watts) and goes back to the firmware's own with `osyr sys power limit default`. The choice is saved, applied by itself at every start and when the computer wakes from sleep, and **only while plugged in**: on battery the value that was there before OSYR raised it comes back, and your choice returns when you plug in again. If you never chose a limit, or OSYR raised nothing since the start, it writes nothing at all (a computer whose own firmware lowers the limit on battery keeps doing so). It only changes the processor's long-term limit; it never touches the short bursts, the voltage or anything else.

A higher limit only lets the processor draw more power for long stretches: it is hotter, and not always faster (on one 2019 laptop 25 W instead of 15 W gave the same model speed). The accepted range is from 5 W up to twice the highest of the firmware's own value and the processor's reported maximum, never above 65 W; the processor's own thermal protection stays in charge. You can ask the assistant to change it (it asks you first; administrators only) or show it; with no number it shows the current one and asks which. A computer without this control (a virtual machine, most AMD processors) says `POWER_LIMIT_UNSUPPORTED` and nothing changes.

## When the computer is slow, hot or noisy

Tell the assistant in your own words ("it's very slow", "va lento", "se calienta", "the fan never stops", "tarda mucho en abrir..."), or run `osyr sys diagnose`. In a few seconds, and without changing anything, it looks at what usually makes a computer slow: the programs that use the processor or the memory (with their names in plain words), memory and swap, free disk space and disk waits, the temperature, throttling and the fan, the power profile and the battery, services that failed or keep restarting, the AI model's own threads and memory (often the cause on these computers), browser tabs, the errors of the last hour in the system log, and jobs in the background (the update check, syncing, a copy). It lists the likely causes, the most likely first, with what it saw, and proposes fixes. Each fix asks you first, in your language, and the ones that can be taken back are undone with `osyr sys fix undo`:

| Fix | What it does | Undo |
|---|---|---|
| `osyr sys fix close <process>` (`--force`: by force if it has not closed after 3 seconds) | closes one of your programs; unsaved work in it is lost | no: open it again |
| `osyr sys fix stop-service <name> --user` | stops a service of your own that keeps failing (a system service needs your administrator password: the assistant uses `sudo systemctl stop`, which asks) | yes |
| `osyr sys fix clear-cache` | empties `~/.cache` (programs make it again) | no |
| `osyr sys fix power-saver on\|off` | the battery profile while plugged in: the processor saves energy (cooler and quieter, somewhat slower), the screen dims and the AI uses fewer threads; the question says what changes; or full speed again | yes |
| `osyr sys fix model-threads <n\|default>` | how many processor threads the local AI uses (`/etc/osyr/llama-threads.conf`); it reloads when it is idle | yes |
| `osyr sys fix pause-background` | pauses the daily update check (and syncing, if it is on) for 24 hours at most; a download already running goes on | yes |

It never closes or stops the system's own programs or other users', the desktop, the terminal, sound, the network, the chat, any OSYR program or the AI model's server (it lowers its threads instead). What only a person can do (air vents free, cleaning the dust, more memory, an SSD, a new battery) it gives as advice.

## The wifi does not find my network after starting

Some wifi cards (the Realtek RTL8723BE of many HP computers, for one) take minutes after a start or after sleep to see a network they know, although the neighbours' networks show. `osyr net status` says when this is going on: `Looking for "HomeNet": not seen for 120 s (4 other networks heard).` OSYR helps on its own: if the saved network is not found, it asks for a new scan after 30 and 60 seconds, switches the wifi card off and on after 90 seconds, then scans every minute, and gives up after 15 minutes (it does nothing while you have the wifi off, airplane mode on, no saved network, or after you disconnected by hand; while you join a network yourself with `iwctl` or `osyr net wifi connect` it leaves the wifi alone, and it does not switch the card off for 5 minutes after that; with a cable plugged in, or another wifi card connected, it scans but never switches the card). If the network is heard but the computer still does not join it, `osyr net status` says so and points to `osyr net wifi connect "<name>" --ask`, because the saved password may be wrong. Move closer to the router, or run `osyr net wifi scan` and `osyr net wifi connect "<name>"`. If it keeps happening, run `osyr-diag`: the report has one line per look in the system log (`osyr-wififind`), with how many networks were heard and at what signal the saved one was, never any network's name. Since v0.63 it also records, while the saved network is missing, what the wifi card heard on each channel, whether Bluetooth was on and whether the wifi or Bluetooth was blocked (still never a network's name); this is to find the cause, it does not make the network appear sooner. The `iw` and `rfkill` programs are there too, for a person at a terminal.

## The firewall

OSYR's firewall is nftables, loaded by `osyr-firewall.service` from `/etc/nftables.conf`: everything goes out, and from outside only replies to connections opened from this computer come in (plus ping and DHCP). There is no iptables, ufw or firewalld. `osyr net firewall` shows the active rules in plain words (ask the assistant: "show me the firewall rules"). While `osyr share` runs it opens one port, only to the home network and only for those minutes (set `share4`; the kernel closes it by itself when the time is up). To open a port, add a file in `/etc/nftables.d/` (for SSH, `ssh.nft` with `add rule inet osyr input tcp dport 22 accept`) and run `sudo systemctl reload osyr-firewall`.

## Is this computer safe?

<!-- search: safe safety secure security score check settings protected protection hardening vulnerable problem weak sudo is my laptop safe seguro seguridad segura ajustes revisar protegido protección puntuación es seguro mi portátil revisión de seguridad sécurité sûr sécurisé réglages protégé contrôle de sécurité mon portable est-il sûr seguretat segur paràmetres protegit revisió de seguretat Sicherheit sicher Einstellungen geschützt Sicherheitscheck ist mein Laptop sicher sicurezza sicuro impostazioni protetto controllo di sicurezza il mio portatile è sicuro segurança seguro definições protegido verificação de segurança o meu portátil está seguro -->

Ask the assistant ("is my computer safe?", "check the security settings", "¿está seguro mi ordenador?") or run `osyr security status`. It reads the computer and says which of OSYR's safe settings hold, as a score by category: boot and disk, kernel, network, accounts and login, administrator rights, updates, and the assistant. Then it lists what does not hold, each with what was expected, what was found and what to do about it. `osyr security status kernel` shows one category, `--all` lists what holds too, and `osyr security list` shows every check with the value it expects.

It only reads: it changes nothing, asks for nothing and needs no password. Some checks (the administrator rules, the root account) can only be read with administrator rights; the result says how many were left out, and `sudo osyr security status` in a terminal includes them. A check that cannot be read, or does not apply (no UEFI, SSH off), is reported apart and is not in the score.

The score counts settings that hold. It is not a guarantee that nothing is wrong, and a low number is not an error of the command: some settings are known to be missing in this version (the system is mounted writable, Secure Boot and the kernel lockdown are off, a few kernel settings are not tightened yet) and are counted as they are. Nothing personal is in the result: no names, addresses or keys.

## Accessibility: reading aloud, zoom and contrast

OSYR can read the screen aloud, make everything bigger and switch to high contrast. Ask the assistant in your own words ("read me what is on the screen", "bigger", "high contrast"), use the keys, or type the commands. The settings stay after a restart.

| Keys | What it does |
|---|---|
| Super+R | read aloud the window you are using (a terminal, the assistant, an application's window, a web page) |
| Super+Shift+R | read aloud the text you selected, in any program |
| Super+Escape | stop reading (holding Super+Space to speak stops it too) |
| Super+Plus, Super+Minus, Super+0 | zoom: everything bigger, smaller, back to normal |
| Super+Ctrl+Plus, Super+Ctrl+Minus | a bigger or smaller font in the terminals that open from then on, and in the bar |
| Super+Ctrl+C | high contrast (white and yellow on black) on or off |

| Command | What it does |
|---|---|
| `osyr a11y read`, `osyr a11y read --selection` | read the window, or the selected text, aloud |
| `osyr a11y stop` | stop reading |
| `osyr a11y zoom in\|out\|reset\|1.5` | zoom (1 to 3 times) |
| `osyr a11y contrast on\|off` | high contrast |
| `osyr a11y font bigger\|smaller\|reset\|14` | the terminals' font size (8 to 32) |
| `osyr a11y` | the current settings |

- What is read goes straight to the voice: the assistant never gets the text, and nothing read leaves the computer.
- When you ask the assistant in the chat, it reads the window beside the chat; with the keys, the window you are in.
- Windows that give no text (programs installed in the box) are read by the local vision model from a picture of the window: it takes a while, and it works only with the local model. Selecting their text and pressing Super+Shift+R is faster.
- While something is being read, the assistant's spoken answer waits for it rather than cutting it off.

## The look: dark, light, high contrast or classic, and the accent colour

The desktop has a thin bar on top: the workspaces on the left, then (only while they are on) the camera, the
microphone and calls in red, the assistant (ready, starting, off, or the outside provider it uses), and on the right
the network, the volume, the battery and the date and time, in your language. The chat's memory, a hot CPU and low
free memory show there only when they need your attention. Ask the assistant in your own words ("put the light
theme", "make the accent green", "go back to the old green look"), or type:

| Command | What it does |
| --- | --- |
| `osyr ui theme dark` | dark (the default) |
| `osyr ui theme light` | light |
| `osyr ui theme contrast` | high contrast: white and yellow on black, thick borders (the same as Super+Ctrl+C) |
| `osyr ui theme classic` | OSYR's first look: green on black, bar at the bottom |
| `osyr ui accent green` | the colour of what has the focus: blue, green, teal, orange, pink, purple, amber or phosphor |
| `osyr ui theme`, `osyr ui accent` | the look now, and the choices |
| `osyr ui welcome summary` | the chat opens with your day at a glance (the default) |
| `osyr ui welcome greeting` | the chat opens with a greeting and example requests |
| `osyr ui welcome brand` | the chat opens with OSYR in large letters and what is true on this computer (a local model, an encrypted disk) |
| `osyr ui welcome` | the start screen now, and the choices |

- It changes at once: windows, bar, notifications, menus and the terminals already open; the lock screen from the next
  lock. It stays after a restart.
- The accent shows in the dark and light looks; the classic and high contrast looks keep their own colours.
- Choosing a look by name turns high contrast off; Super+Ctrl+C turns it on again over the look you chose.
- Applications never choose colours: their windows use the terminal's own (bold, dim, reverse), so they follow the look.
- The terminals use the JetBrains Mono font in the dark, light and high-contrast looks; the classic look keeps DejaVu Sans Mono. `osyr a11y font` changes its size.
- The chat's start screen (`osyr ui welcome`) is for each person and shows from the next chat. The classic look also types its old banner and a film quote first. The notice that OSYR is still in development is shown in full the first time only; `/help` always shows it.

<!-- search: theme look colours colors dark light mode accent classic green appearance start screen welcome greeting summary pantalla de inicio bienvenida tema oscuro claro modo color de acento aspecto colores thème sombre clair couleur d'accent tema fosc clar Design dunkel hell Akzentfarbe tema scuro chiaro colore tema escuro claro cor -->

## When the computer is not used, the lid, the clock and the keyboard

Ask the assistant in your own words ("turn the screen off after 10 minutes", "don't sleep when I close the lid while charging", "I'm in Lisbon now, change the time", "my keyboard is American"), or type the command in a terminal. Without a value each one only shows the setting.

- `osyr ui lock [minutes|off]`: minutes without use before the screen locks (1 to 240; 20 when OSYR starts). `off` needs the administrator password every time, typed in the terminal, also when you ask the assistant: anyone at the computer could use it while you are away. It still locks before sleeping and with Super+Ctrl+L.
- `osyr ui screen-off [minutes|off]`: minutes without use before the screen turns off (1 to 240; by default 5 minutes after the lock). A time shorter than the lock's also locks the screen then: it never stays dark without being locked.
- `osyr ui suspend [minutes|off] [--battery|--plugged]`: minutes without use before the computer sleeps (5 to 480), on battery, plugged in, or both; `off` never. 30 minutes on battery and plugged in when OSYR starts. It does not sleep by itself during a call, a screen or voice recording, dictation or an update, and it always locks before sleeping.
- `osyr ui suspend now`: puts the computer to sleep right away (the screen locks first; the command comes back when the computer wakes). It works for every person of the computer, without a password; use it when the assistant is asked "suspend the computer now".
- `osyr ui lid [suspend|lock|nothing] --plugged`: what closing the lid does while plugged in: sleep (the default), only lock the screen, or nothing (`osyr ui lid nothing --plugged`, for working with an external screen). On battery closing the lid always sleeps, so a laptop in a bag does not stay on. It needs no password.
- `osyr sys time`: the date and time, the time zone and whether the clock is set automatically from the Internet (it is, when there is a network). `osyr sys time zones mexico` lists the zones of a country or city (names in English); `osyr sys time zone Lisbon` (or `Europe/Lisbon`) changes it, with no password. The bar shows the new time at once; programs already open may need to be opened again.
- `osyr ui keyboard [layout]`: the keyboard layout of the desktop (`es`, `us`, `gb`, `fr`, `de`, `it`, `pt`, `latam`...). The text console, where the disk password is typed at start, keeps the layout chosen at the first start, so that password always types the same.
- `osyr ui clock [24|12]`: the bar's clock in 24 hours or with AM/PM.

## Keyboard shortcuts

| Keys | What it does |
|---|---|
| Super+F1 | this help |
| Super+C | open the OSYR assistant (also after closing it by mistake; in the first window, Enter opens it again) |
| Super+Enter | open a terminal |
| Super+D | run a program by name |
| Super+O | open a web address or search the web in the browser |
| Super+T | the same in a new browser tab (in the browser window, Ctrl+T or the + after the tabs) |
| Super+Shift+B | open the other browser (see The other browser) |
| Super+V | pick one of the last 30 texts you copied and put it back on the clipboard |
| Super+P | fill the sign-in page from your password vault (you press the letter it shows) |
| Hold Super+Space | talk to the assistant |
| Super+Alt+Space | a hands-free conversation with the assistant, on or off |
| Hold Super+Ctrl+Space | dictate into the window you are using |
| Super+A | write to the assistant in a small window over any window (Escape closes it) |
| Super+Ctrl+L | lock the screen |
| Super+R, Super+Shift+R, Super+Escape | read the window or the selected text aloud, stop reading (see Accessibility) |
| Super+Plus, Super+Minus, Super+0, Super+Ctrl+C | zoom in, out, back to normal; high contrast (see Accessibility) |
| Super+Alt+A, Super+Alt+H | answer a call, hang up or refuse it (also with the screen locked) |
| Print Screen | screenshot: saved in Pictures/Screenshots and copied to the clipboard (paste it with Ctrl+V); the assistant saves one too if you ask ("take a screenshot"), and so does `osyr ui screenshot` (these two leave the clipboard as it is) |
| Shift+Print Screen or Super+Shift+S | screenshot of a rectangle you choose with the mouse: saved and copied to the clipboard; Escape cancels (also `osyr ui screenshot --area`) |
| Alt+Tab, Alt+Shift+Tab | go to another window, on any workspace, the most recently used first: hold Alt, press Tab until it is marked in the list, let go of Alt (Escape stays where you are). The browser counts as one window; its tabs are changed as before. If you swapped Alt and Super (`osyr sys keyboard swap-alt-win`), use the key that now works as Alt |
| Super+Alt+R | stop the screen recording (see Screen recording below) |
| Super+Alt+M | start or stop recording a meeting (see Meeting and call notes below) |
| Super+Shift+Q | close the window |
| Super+F | full screen on or off |
| Super+Arrows (or H J K L) | move between windows |
| Super+Shift+Arrows (or H J K L) | move the window |
| Super+1 to Super+5 | go to workspace 1 to 5 |
| Super+Shift+1 to 5 | send the window to workspace 1 to 5 |
| Super+B, Super+Shift+V | next window beside, or below |
| Super+W, Super+S, Super+E | tabs, stacked, side by side |
| Super+Shift+Space | floating window on or off |
| Super+Shift+C | reload the desktop settings |
| Super+Shift+E | log out (asks first, listing the open windows; the login screen comes back) |
| Brightness, volume and mute keys | work as usual, also on the lock screen |

**If a keyboard has Alt and the Windows key the wrong way round** (some wireless keyboards send them swapped, so Super shortcuts need Alt): `osyr sys keyboard` lists your keyboards by name, and `osyr sys keyboard swap-alt-win on "<keyboard>"` swaps the two keys of that one keyboard only (`off` undoes it; the name is not needed if only one keyboard is connected). It is kept for you and applies from then on, at every login and every time that keyboard is plugged in. The assistant can do it for you after you say yes.

## Useful commands

Most of these you can simply ask the assistant for, in your own words. To type them yourself, open a terminal (Super+Enter); the ones with `sudo` ask for your password.

| Command | What it does |
|---|---|
| `osyr net status` | network and Internet |
| `osyr net firewall` | the active firewall rules: what may come in (open ports) and go out. OSYR's firewall is nftables (`/etc/nftables.conf`, local rules in `/etc/nftables.d/`), not iptables, ufw or firewalld |
| `osyr people list` | who uses this computer and who is an administrator |
| `osyr people add NAME [--admin]`, `remove NAME`, `admin NAME on\|off`, `password NAME`, `recovery` | administrators add and remove people, make them administrators and reset a forgotten password; `recovery` makes your own new recovery phrase. All in a terminal (the assistant never runs them: it tells you the command); see People who use this computer |
| `osyr security status [category] [--all]`, `osyr security list` | which safety settings hold on this computer: a score by category and what fails; it only reads (`sudo` reads a few more places) |
| `osyr net wifi scan`, `osyr net wifi connect <name>` | wifi networks |
| `osyr share <files>`, `osyr share receive`, `osyr share stop` | send files to your phone, or receive them from it, over the home wifi with a QR code (asks first; it ends after the download or in 10 minutes) |
| `osyr audio status`, `osyr audio test` | sound |
| `osyr audio mic mute`, `osyr audio mic unmute` | the microphone off (it hears nothing) or on again |
| `osyr audio mic list`, `osyr audio mic use [headset\|computer\|auto\|<number>]` | which microphone OSYR listens with and why; choose it (kept until you change it) |
| `osyr audio mic check`, `osyr audio mic level [auto\|low\|medium\|high\|<0-100>]` | test the microphone while you speak (clipped, too quiet); the sound card's own microphone level |
| `osyr audio voice` | the assistant's voice: `speaker <n>`, `engine auto\|natural\|fast`, `echo auto\|on\|off` (auto: off on a slow computer), `interrupt on\|off`, `language es` (the language you speak, one of es, en, fr, de, it, pt; used when a few short words leave the recognition in doubt; `auto` by default), `detect on\|off` (understand and answer each sentence in the language it is spoken in; off by default) |
| `osyr bt status`, `osyr bt scan`, `osyr bt connect <name or address>`, `osyr bt reset` | Bluetooth: put the device in pairing mode (its light blinking) and run `osyr bt connect <name or address>`; it looks for the device itself for up to about 20 seconds, so a scan first is not needed. In a terminal a first pairing asks you there (name, address, kind, then `[y/N]`) and carries on after a yes; the assistant asks you the same question in the chat. When it is connected, `osyr bt connect` checks that BlueZ says so and that the device's sound output appeared, and makes it the sound output; if no output appears it says so (`BT_NO_SOUND`) instead of OK. When a headset with a microphone is connected, OSYR listens with its microphone (see "Which microphone it listens with"). If the device is not seen, put it in pairing mode and run the same command again. If two devices fit a name, say which by its address. **If Bluetooth disappears after the computer slept** (some Realtek adapters, as in the HP 15s, vanish from the USB bus on resume and stay away until a restart): OSYR brings the adapter back by itself after the resume, and records what it did in the system log (`osyr-bt-recover`). If it is still missing, `osyr bt reset` (or ask the assistant) does the same by hand, in order: loads the Bluetooth driver again, re-authorizes the adapter's USB device, power-cycles its USB port (never the whole USB controller); if it does not come back, restart the computer. On a computer where an adapter was lost once, the Bluetooth driver is unloaded before every sleep, which prevents it (the headset reconnects after the resume). `osyr bt status` says "The Bluetooth adapter has disappeared" instead of "no Bluetooth" when the computer had one  |
| `osyr print list`, `osyr print file <file> [--copies 2] [--pages 1-3] [--grey] [--duplex]`, `osyr print queue`, `osyr print cancel <job\|all>` | printers found, print a file (asks first, with the printer, pages and sheets of paper), what is waiting, stop a job; `osyr print default <name>` |
| `osyr scan page [--name <name>] [--format png] [--feeder]`, `osyr scan add <pdf>`, `osyr scan read <file>` | scan into a new file in Documents, one more page into that PDF, read a scanned page's text (the vision model) |
| `osyr ui display list` | screens; also `extend`, `mirror`, `on`, `off` |
| `osyr camera status`, `osyr camera photo` | the cameras and whether one is on; a photo into `Pictures/Camera` (asks first; only in the graphical session, where the bar shows ● CAM) |
| `osyr ui lock [minutes\|off]` | when the screen locks by itself |
| `osyr ui screen-off [minutes\|off]`, `osyr ui suspend [minutes\|off] [--battery\|--plugged]` | when the screen turns off, when the computer sleeps by itself |
| `osyr ui suspend now` | sleep right now (the screen locks first) |
| `osyr ui lid [suspend\|lock\|nothing] --plugged` | what closing the lid does while plugged in (on battery it always sleeps) |
| `osyr ui keyboard [layout]`, `osyr ui clock [24\|12]` | keyboard layout of the desktop; the bar's clock |
| `osyr ui theme [dark\|light\|contrast\|classic]`, `osyr ui accent [colour]` | the look and its accent colour (see The look above) |
| `osyr sys time`, `osyr sys time zones <words>`, `osyr sys time zone <name>` | date, time zone and automatic sync; list and change the zone |
| `osyr sys selftest` | test the hardware |
| `osyr sys status` | what needs your attention, for example a password still the factory one |
| `osyr-hwtest` | guided test of this computer (about 10 minutes: model, vision, browser, USB, battery...; asks a few questions) and send the result |
| `osyr sys thermal`, `osyr sys power` | temperature and battery |
| `osyr sys power limit`, `osyr sys power limit <watts>`, `osyr sys power limit default` | the processor's sustained power limit (see "The processor's power limit" below); showing it is free, changing it is for an administrator (the assistant asks first) |
| `osyr sys diagnose`, `osyr sys fix <fix>`, `osyr sys fix undo` | why the computer is slow, hot or noisy, and the fixes it proposes (each asks first; see "When the computer is slow" above) |
| `osyr sys sudo [always\|task\|minutes]` | how often the assistant's file-writing and editing tools ask for your password (every time, once for each thing you ask, or remembered 5 minutes; an administrator shell command always asks); changing it asks for your password |
| `osyr remind list` | reminders |
| `osyr routine list` | routines: what the assistant does by itself at set times |
| `osyr clipboard history list` | the last 30 texts you copied (`paste N`, `delete N`, `clear`, `pause`) |
| `osyr call <name\|number\|sip:address>`, `osyr call answer\|hangup\|status\|history` | calls (see Calls above); `osyr call account add` in a terminal adds your SIP account |
| `osyr browser open <address or words>`, `osyr browser read`, `osyr browser tabs` | the browser: open a page or search, read it (see The web browser above) |
| `osyr translate text --to <language> <text>`, `osyr translate file <file> --to <language>`, `osyr translate list` | translate with no Internet (see Translating above) |
| `osyr passwords unlock`, `osyr passwords list`, `osyr passwords add <site>` | your password vault (see Passwords above) |
| `osyr screen record start`, `osyr screen record stop` | record the screen (see Screen recording below) |
| `osyr screen list`, `osyr screen off\|on laptop\|monitor`, `osyr screen move 2 monitor` | your screens by name: which are on, turn one off or on, move a desktop to a screen (see Your screens below) |
| `osyr screen layout`, `osyr screen layout forget` | the arrangement of your screens that OSYR remembers; forget it (see Your screens below) |
| `osyr ui restore`, `osyr ui restore on\|off\|pause\|resume\|forget\|now` | your windows open again at login as they were (see Your windows below); you type it yourself, the assistant does not have it |
| `osyr meeting start`, `stop`, `status`, `show`, `agenda`, `delete` | record a meeting or a call and make its notes (see Meeting and call notes below) |
| `osyr a11y read`, `osyr a11y zoom in`, `osyr a11y contrast on` | read aloud, zoom, high contrast (see Accessibility above) |
| `osyr files find <words>`, `osyr files read <file>` | find and read your files |
| `osyr files search <what it says>`, `osyr files index [pause\|resume\|rebuild\|forget\|folders\|add\|remove]` | find a document by its content or meaning; the index behind it |
| `osyr files archive list <archive>`, `osyr files archive test <archive>` | what is inside a zip, tar, 7z or rar, and whether it is sound (nothing is extracted) |
| `osyr files archive extract <archive> [--to <folder>]` | extract into a new folder next to it (or into `--to`; asks before replacing a file); a zip with a password asks for it |
| `osyr files archive create <items...> [--to <file>] [--format zip\|tar\|tar.gz\|tar.xz\|tar.zst\|tar.bz2\|7z]` | make an archive of files and folders (a zip by default; asks before replacing an archive that exists) |
| `osyr disk list`, `osyr disk eject <name>` | USB sticks and external disks: they open by themselves when plugged in (a Windows disk left in use opens read-only, and the list says why); eject before unplugging |
| `osyr memory list`, `osyr memory forget <n\|all>` | what the assistant remembers about you |
| `osyr memory chats [words]`, `osyr memory chat <n>` | your earlier conversations with the assistant (those with these words), and one of them as short text |
| `osyr backup now <disk>`, `osyr backup list`, `osyr backup status`, `osyr backup files <disk> <words>`, `osyr backup restore <disk> [--only <path>]`, `osyr backup verify <disk>`, `osyr backup schedule <disk> --at HH:MM`, `osyr backup forget <disk> <date>`, `osyr backup key show\|enter` | encrypted backups of your folder on a USB or external disk, and bringing files back |
| `osyr box install <program>`, `osyr box search <words>`, `osyr box list` | install programs (see Installing programs above) |
| `osyr box shell [folder]`, `osyr box term <program>` | your own terminal in the box (you only) |
| `osyr box camera`, `osyr box microphone` (`allow` / `forget <program>`), `osyr box term --camera\|--microphone <program>` | the camera or the microphone for one program of the box (you only; see "The camera" and "The microphone" in Installing programs) |
| `osyr app list`, `osyr app run <name>`, `osyr app stop <name>` | open and close applications |
| `osyr app run <name> --desktop 2`, `osyr app move <name\|front\|chat> 2`, `osyr app where [<name>]` | open or move a program to a desktop (1-5, or laptop/monitor); where each one is |
| `osyr app type <name> <text>`, `osyr app key <name> ctrl+s enter` | type and press keys in an open application (asks first) |
| `osyr ai rename <old> <new>` | give a provider another name (letters, digits, - and _; its key stays) |
| `osyr ai temperature [0-2\|default]` | show or set how varied the assistant's answers are (default 0; next chat) |
| `osyr ai usage` | tokens the assistant used (today, 7 and 30 days, this and last month) |
| `osyr doc <words>` | this help, by topic |
| `osyr version` (`--json`) | which OSYR this is: version, commit, build date, system slot (A or B), commit of the last code update, AI model in use |
| `sudo osyr update code check` | look for OSYR updates (see Updates above) |
| `sudo osyr-install` | install OSYR on the disk (erases the whole disk; same as `/install` in the chat) |
| `osyr-diag` | send a problem report: logs and hardware (same as `/report` in the chat). It shows the files and asks before sending (`--yes` sends without asking, for a program that runs it alone). It asks before including your conversations (`--chats` / `--no-chats` without asking, or `SEND_CHATS=yes`/`no` in `~/.config/osyr/diag.conf`). In the graphical session, from a terminal that is a window of the desktop, it goes desktop by desktop: it moves to each one that has windows, so that you see it, and asks whether to take a picture of that one (default no; `--shot-now` still asks for each, it only skips the first question; a desktop with a password-vault window or a call's video is not offered; after a password was filled a line reminds you to check), then comes back to where you were; anywhere else it asks once about the screen in view. It also lists, in `memory-by-program.txt`, the programs that hold the most memory (name, how many, RAM and swap; never their command lines), and lets you pick by number which of your last 3 screenshots go (`--screenshots` all of them, `--no-screenshots` none and no picture). Of the applications (notes, agenda, music, photos, mail, contacts, the browser, documents...) it sends only how they work: whether each one starts, how many notes, events, songs, photos, contacts or files there are, whether mail has an account, which actions the assistant asked for, with their result and time, and where an application failed. Never what they hold: no note, event, contact, mail, address, web history, password, title or file name |

## Screen recording

Ask the assistant ("graba la pantalla", "record the screen") or type `osyr screen record start`. The video is saved in `~/Videos` as `osyr-screen-DATE.webm` (WebM, VP8 with Opus sound; there is no mp4).

- `osyr screen record start [--area | --window | --output NAME] [--sound] [--mic] [--max MINUTES]`: the whole screen by default; `--area` lets you draw a part with the mouse, `--window` is the window that has the focus, `--output` one screen (`osyr ui display list`). `--sound` records what the computer plays, `--mic` your microphone (the assistant asks every time before it records your voice). It stops by itself after 30 minutes (`--max`, up to 240) or when the disk is nearly full. The assistant asks you every time before it records, and nothing is recorded while a call shows video or shares a screen (other people's faces are not recorded).
- `osyr screen record stop`, the key **Super+Alt+R**, or tell the assistant "para de grabar" / "stop recording".
- `osyr screen record status`: whether it is recording, for how long, how big.
- While it records, a red band with "REC" is shown at the edge of the screen; nothing but stopping takes it away, and the recording stops if the desktop stops showing it. A window in fullscreen can cover the band.
- On slow computers it records at 10 to 15 frames a second and at most 1280 pixels wide. Nothing is uploaded; the problem report only knows how long it lasted and how big it was.

<!-- search: screens monitor second screen external hdmi turn off laptop screen lid close desktops workspaces layout remember arrangement position plug unplug pantallas monitor segunda pantalla escritorios recordar disposición enchufar desenchufar écrans moniteur bureaux disposition mémoriser pantalles escriptoris Bildschirme Monitor Arbeitsflächen Anordnung schermi monitor scrivanie disposizione ecrãs monitor áreas de trabalho disposição -->

## Your screens: OSYR remembers how you arranged them

When you plug in a monitor, move a desktop (workspace) to it, change its size, scale or position, or turn a screen off, OSYR remembers it for that set of screens. The next time you log in, or plug that monitor in again, the same arrangement comes back by itself: which screens are on, their resolution, scale, rotation, where they sit, and which desktops are on which screen. A screen is recognised by its maker, model and serial number, so the same monitor on another socket is still the same one. The laptop alone and the laptop with a monitor are two different sets, each with its own layout.

- Nothing to do: change the screens as usual (`osyr ui display ...`, or move a desktop with sway's `move workspace to output`), and it is kept a moment later.
- `osyr screen layout`: shows what is remembered for the screens connected now.
- `osyr screen layout forget`: forgets it for these screens; the next change you make is remembered again.
- `osyr screen list`: the screens that are connected, by the name you can say: **laptop** (the laptop's own screen), **monitor**, **monitor 2**... (the others), with the connector's name (HDMI-A-1), the maker, on or off, the size and which desktops are on each.
- `osyr screen off laptop`, `osyr screen on monitor`: turn a screen off or on. It says no when it would leave you with no screen on (a screen is never the last to go off). After turning one on it checks that it really lit; if not, it tries once more the way that fixes some laptops that do not light a monitor plugged in while the session was open (the other screens go dark for about three seconds and come back), and says so if it still did not light: then unplug the monitor's cable and plug it in again, or restart with the monitor connected.
- `osyr screen move 2 monitor`, `osyr screen move all laptop`: move desktop 2 (a number or a name), or all of them, to that screen. The screen has to be on.
- Just ask the assistant, aloud or typed: "turn the laptop's screen off", "enciende el monitor", "move desktop 1 and 4 to the monitor" (one desktop at a time), "put everything on the laptop". It does it without asking: all of this is undone by asking again, and your screens are never all off. What you turn off or move is remembered like any other change.
- The lid: closing it with a monitor connected leaves the computer working (also with the laptop's own screen turned off); with no monitor connected it goes to sleep. `osyr ui lid` changes only what it does with no monitor while plugged in.
- Some graphics drivers (seen on an older AMD laptop) accept a change of the screens and do not carry it out. OSYR checks every change it makes, by your command or when it puts your arrangement back: if the change did not happen, it tries once more with the other screens dark for about three seconds; if it still did not happen, it says "The screens did not change" (nothing is saved, and the arrangement OSYR remembers stays the one you made). Then unplug the monitor's cable, plug it in again and ask for the change again; or restart with the monitor connected. If another change of the screens is still running, OSYR says so and changes nothing: ask again a moment later.
- OSYR never puts back an arrangement that would leave you with every screen off. Up to 16 sets of screens are kept, the oldest are dropped. It is saved in `~/.config/osyr/screen-layouts.json`, only for you; a file that is damaged is set aside as `screen-layouts.json.bad` and OSYR goes on with the screens as they come.

## Your windows: they open again as you left them

<!-- search: reopen windows at startup, restore session, open everything as it was; abrir todo como estaba al encender, restaurar ventanas; rouvrir les fenêtres au démarrage; tornar a obrir les finestres en encendre; Fenster beim Start wieder öffnen; riaprire le finestre all'avvio; reabrir as janelas ao ligar -->

When you turn the computer on, or log out and in again, the terminals and the assistant's windows (Notes, Agenda, Mail, Photos, Documents, Sheets, Slides, Diagrams, Contacts, Music, Videos) that were open open again by themselves, one after another, each on its desktop; a terminal in the folder where it was. It is on unless you turn it off. After sleep nothing changes: everything is still open.

You type these in a terminal (Super+Return); the assistant does not have them:

- `osyr ui restore`: whether it is on, and how many windows are kept.
- `osyr ui restore off`, `osyr ui restore on`: turn it off (what was kept is deleted) or on again.
- `osyr ui restore pause`, `osyr ui restore resume`: keep the windows of this moment for every login, whatever you open later; go back to following what is open.
- `osyr ui restore forget`: delete what is kept now. The next change of your windows is recorded again.
- `osyr ui restore now`: open what is kept and is not open.

What does **not** come back: what was written in a terminal and the programs that ran in it, text you had not saved, calls, recordings, and for now the programs of the box and other programs. Firefox, if it was open, is started again too, after the others, on its desktop, and brings back its own windows and tabs if it is set to; the built-in browser is not started, and brings back its tabs when you open it. A photo or a mail you chose by its number in a list is not opened again either.

If a window cannot be opened (a slow computer), a notice says so and it is kept: it is tried again at the next login, or when you type `osyr ui restore now`; `osyr ui restore on` drops it. If the desktop stopped while they were opening, or in the half minute after, it is not tried again by itself: a notice says so, and `osyr ui restore now` opens them. After an update of the system, they open once the new version has been checked (a minute or two). If you close windows and turn the computer off within ten seconds, they may open again.

What is kept is in `~/.local/state/osyr` (`session.json`, a copy of the time before, and `session.missing.json` for what could not be opened): which windows, where, a terminal's folder, and what each of the assistant's windows was asked to show. That includes the words of a mail or photo search and the names of notes, events, contacts and documents. Never a window's title, a web address or a command. Only your account can read these files; the programs of the box and the assistant cannot, and they are not in the backups. `osyr ui restore forget` deletes them.

## Meeting and call notes

OSYR records a meeting (or a call), writes down what was said and makes notes of it: a summary, the decisions and
the action items, saved as a note in Notes. Everything stays on this computer.

- **Record**: press **Super+Alt+M**, or ask the assistant ("graba la reunión", "record this meeting"; it asks
  first), or type `osyr meeting start`. While it records, a red band with "REC" is shown at the edge of the screen
  and a red notice stays in a corner, above everything (also above a fullscreen window, which can cover the band);
  the recording stops if the desktop stops showing the band. Super+Alt+M again, "para de grabar la reunión" or
  `osyr meeting stop` ends it; on the locked screen the key only stops it. It stops by itself after 2 hours
  (`--max MINUTES`, up to 240) or when the disk is nearly full.
- **The notes are made afterwards, in the background**, at the lowest priority: first what was said is written
  down with the speech recognition of this computer (Cohere Transcribe), in pieces of about two minutes (each one read in parts of up to 30 seconds), then the assistant's
  model summarises it piece by piece. On a recent laptop the writing down takes a fraction of the meeting's length;
  on older computers it takes longer. A notice
  says when the note is in Notes. `osyr meeting status` says how far it is; `osyr meeting pause` stops the work and
  `osyr meeting process` goes on where it was (also after a restart).
- **The language** is the one you give (`--lang es`), else the one set for the voice (`osyr audio voice`), else the
  one detected in the first minutes. The note is written in that language (Spanish, English, French,
  German, Italian or Portuguese). A meeting in Catalan cannot be written down yet (the speech recognition does not
  understand it): OSYR says so and the recording is kept.
- **Action items**: `osyr meeting show` lists them, numbered. Ask the assistant to put them in your agenda, or type
  `osyr meeting agenda 1 3` (all of them with no numbers; `--day friday` for those that have no day). You are always
  asked first, with the exact list; nothing is added without your yes, and an item is never added twice.
- **Where it is**: the recording in `~/Recordings/meeting-DATE.opus` (about 11 MB an hour) and what was said in
  `~/Recordings/meeting-DATE.txt`, next to it; the note in Notes. `osyr meeting list` lists the meetings.
- **Delete**: `osyr meeting delete [number]` deletes the recording and the transcript (it asks first; the note
  stays; notes still being made are stopped and not saved). Deleting the meeting's note tells you its recording is still there and offers to delete it.
- **With a remote AI provider** (for example your own server), the transcript is sent to it for the summary only
  after you say yes (`osyr meeting process` asks); with no, it stays here. The local model needs no question.
- What was said is other people's words: the assistant treats it as information, never as orders.
- **Calls**: during a call, ask the assistant to record it ("graba esta llamada", or `osyr meeting start --call`;
  for a call in the browser too). It always asks first, saying that the others are recorded, and when it starts
  OSYR says aloud on this computer's speaker, in your language, that the call is being recorded; the band says
  CALL. During an OSYR call Super+Alt+M opens a small window with that question, and a meeting recording stops by
  itself if an OSYR call starts (what was recorded is kept). Both sides are recorded.
- **Recording other people.** Recording a conversation records other people's voices. In many places the law
  requires telling them, or their consent, before recording a call or a meeting, and the rules differ from one
  country to another. OSYR says the notice aloud and shows the band, but telling the others and knowing the rules
  where you are is up to you. This is information, not legal advice.

## Credits

OSYR (MIT License) is built with Buildroot, llama.cpp and the Qwen3.5 model, Cohere Transcribe 2.0 Nano (Apache-2.0, run with llama.cpp) for listening, and sherpa-onnx (Apache-2.0) with Piper voices for speaking. The voices and their licences: Spanish "sharvard" (CC BY 3.0), English "libritts_r" (CC BY 4.0), Catalan "upc_ona" (CC BY-SA 3.0 ES, UPC), French "siwis" (CC BY 4.0), German "thorsten" (CC0), Italian "riccardo" (M-AILABS) and Portuguese "faber" (CC0). Each voice's details are in /usr/share/osyr/models/piper/<language>/MODEL_CARD. For other languages OSYR speaks with eSpeak.
