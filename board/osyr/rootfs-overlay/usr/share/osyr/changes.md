# OSYR: what each version brought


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

## v0.39.0 — 2026-12-05
### new
- Notes: the assistant keeps your notes and lists. Say "note down that the dentist is on Thursday at 10:30", "add eggs to the shopping list", "take the milk off", "what's on the list?", "show me the list" (it opens in a window beside the chat), "undo that" or "delete the trip note" (it asks first, and the note goes to a trash). No fixed phrases: ask as you would ask a person. The notes are plain text files in the `Notes` folder of your home. From the terminal: `osyr notes`.
- Notes is the first application built with Falken, the way OSYR's applications are made for an assistant to use: more will follow.
### security
- What a note says reaches the assistant marked as the note's content, never as an order to follow. Notes follows no link placed in its folder, and what it keeps for itself (the trash and the earlier versions of each note) cannot be read or changed by the assistant's other commands.
- A yes that an application asks for (deleting a note) can only come from you: one written by the assistant is refused, and the pending question leaves nothing on the disk that would let it be repeated.
### fixes
- Finding a file: when no file's name has the words you gave, OSYR looks inside the text files at once, where before the assistant had to ask a second time.

## v0.38.0 — 2026-12-05
### security
- OSYR installed on a disk without encryption asks for your password when the computer starts. With an encrypted disk the session still opens by itself, once per start: after you log out, the password is asked. Running from the USB stick is unchanged.
- An address given as a number (in `ping`, `dig`, `host`, `nslookup` and the like) passes without a question only when it is this computer, an address of a home network, one you typed, or one of the two well-known name servers (8.8.8.8 and 1.1.1.1). Any other asks, and the question shows the address in its plain form. `ping` asks before sending many packets, large ones, or fast.
- Updates: a signed version carries its own name inside the signature, and a version signed before the one you have is not offered again. A system update installs the very description it checked. The question before a code update says where the code comes from, and says so when the source is not signed.
### new
- OSYR knows which version it is and what each one brought: ask the assistant, or run `osyr doc changes` (an earlier one: `osyr doc changes v0.37.0`).
### fixes
- When the assistant presses keys in a program and a dialog is open (a "Save as" box), the keys go to the dialog; before, they went to the main window and nothing was saved. The assistant is also told the window's title as it is after the keys, and whether a window opened or closed.
### updating from v0.37.0
- If your disk is not encrypted, the computer asks for your password at the next start: it is the one you chose at the first start.

## v0.37.0 — 2026-12-05
### security
- This version is the first part of a security review of the whole of OSYR. Most of it is the assistant asking in more places, and OSYR trusting less of what it reads. What protects what, and the limits it has today, is in docs/SECURITY.md.
- The first start cannot be finished with the password the image ships with, which is public. You choose one of your own (at least 8 characters; not `osyr`, not your user name, not a row of keys), and root's account is locked in the same step. The installer to disk refuses to go on while a factory password is still in force. A system set up before this version shows a warning in `osyr sys status` and at the start of the chat until the password is changed.
- An empty password is accepted nowhere: not at login, not at the lock screen, not by `sudo`.
- The assistant asks before more commands: one of more than one line, one it cannot read the way the shell will, one with a hidden control character, a program started by its path from outside the system's folders, a reading command with an option it does not know to be harmless, a line that only sets a variable, a word that the shell would work out a second time (as `test -v` and `printf -v` do), and a program started behind `nice`, `env`, `timeout` or `time` with an option it does not know, or behind one of those written as a path (`./nice`). Plain reading commands still run without a question.
- Where a command has a pattern (`*`, `?`, `[a-z]`), the shell writes the names of files in its place, and the assistant now judges the command with that in mind. Every file a pattern stands for is checked, however many there are. The command asks when one of those names could reach the program as an option (a file whose name begins with `-`), and when the pattern is among the words of a program that does not take a plain list of files (`test`, `printf`, `uniq`, `systemctl`…), where a name could become a script, a command word or the file that is written. It also asks for a word the shell opens in a way OSYR does not follow exactly: a range in braces (`{1..5}`), a set such as `[^a]`, and the shell's short names for a folder (`~-`, `~name`). `cat *.txt`, `ls *`, `grep word *` and the like run as before, and so does a pattern inside quotes.
- The tools that both show and change the state of the system (`systemctl`, `loginctl`, `busctl`, `pactl`, `bluetoothctl`, `iwctl`) pass only when it is certain which word is the command: every option has to be a known one, with a value or without, since the word after an option can be its value. An option that only lists (`kill -l`, `unzip -l`, `fdisk -l`, `mount -l`) counts only when written as such, not as a letter inside another option. `env -i` asks: it would take away the settings every command of the assistant runs with.
- A name or an address on the network that you did not type is not looked up, pinged or opened without a question, and the question shows all of it. For a web address the question is about the very address that will be opened, and the site counts as typed by you only when the address is written plainly and the site is a full name (with a dot), a number address or this computer: a single word such as `router` is asked about, and an address with a backslash, a space or a `-` in front of the name is refused. What you type yourself in a terminal, and searches, work as before.
- `git` commands that only read ask first when the repository's own settings would make git start a program, when the repository is kept somewhere else, and (for `git status` and `git diff`) when it has other repositories inside it. The question says why. `git log` and the like do not ask about the last.
- A confirmation is yours to give: the assistant cannot write the answer to one into its own command. Typing into a program, changing where conversations are sent, handing a saved conversation to an outside provider and deleting the box wait for your yes, every time.
- The places the assistant leaves alone are one list for every part of OSYR: keys and passwords, OSYR's own settings, saved conversations and its logs. The files that run at every login can be read, but a change to one always asks, says what kind of file it is, and never offers "always". A search or a copy over a whole folder with such a place inside asks for a narrower folder, also when the folder is named with a pattern (`~/.conf*`) or when two folders are compared with `git diff`; `grep -r word ~/Documents` works as before. A search through a folder also counts the files that the links inside it lead to, and a search that names no folder counts the one it runs in. A program that only shows names (`du`, `file`, `tree`, `find`) counts as one that reads when an option makes it take its list from a file.
- The copy to an external disk (`osyr backup`) leaves out the single files that hold passwords (`~/.netrc`, `~/.git-credentials`, `~/.aws/credentials`), as it already left out the folders of keys. If a copy made with an earlier version holds them, the next `osyr backup run` removes them from the disk.
- The assistant's ordinary commands no longer share the chat's terminal, so they cannot use the password that `sudo` remembers. Administrator commands you approve work as before.
- The updater no longer writes in your home folder as administrator and never follows a link when it writes, saves or undoes a file. Your shell files are brought up to date at the start of each session, as you, from a copy kept in the system.
- The box of installed programs: a program's name and a search word are handed to it as plain words; it is neither made nor started while a link stands where one of the folders it hides should be (the message names the folder); and it hides more of OSYR's own folders from the programs inside.
- The problem report (`/report`) sends a fixed list of logs, shows the files with their sizes, asks before uploading and deletes its bundle afterwards. Run with nobody at the terminal, it needs `--yes`. On our side, the service that receives the reports runs under an account of its own, with no access to home folders and no network beyond its machine.
- Read more strictly, so that only what is expected is taken: the lock time, the chat's keys, the resolution given to `osyr ui display mode` and the text of notifications. One folder of the system that every program could write in is closed.
### new
- How long `sudo` remembers your password for the assistant's administrator commands is a setting: `osyr sys sudo always|task|minutes` (five minutes, as before, unless you change it). Changing it asks for your password and never offers "always".
- The status bar shows how busy the processor is, next to its temperature.
### changes
- The price of the above: the assistant stops to ask where it used to go on. Say yes once to a command you trust; "always" is not offered for the most sensitive ones.
- A box made by an earlier version is made again once, by the first command that uses it, and keeps its programs. It takes a few minutes and closes the box's windows; the chat shows the progress, and it can be interrupted without losing anything. If the disk is too full for it, the message says how much room is needed, and `osyr box remove` still works to free it.
- Known limit: in some programs of the box, "move to the trash" now answers that it cannot, because the folders the box hides stand between your files and the trash. Deleting works. Outside the box nothing changes.
- `osyr web open` no longer opens an address written with a space or a backslash in it: it says so (a space in an address is written `%20`). Several words are still a search.
- After the update a restart is asked for: the check of the factory passwords starts with the system.
### fixes
- The note of the last conversation that a new chat starts with is taken from the one written last, not the one begun last.
- `osyr ui display mode` with something that is not a resolution says so and lists the display's modes.
### updating from v0.36.0
- This update is installed by the updater of the version you already have, so the updater's own fixes count from the next update on. Before you update, see that `~/.bashrc` and `~/.bash_profile` are ordinary files and that no file ending in `.osyr-tmp` sits next to them. If a program you do not trust may have run in your account, start from a new image instead of updating.
