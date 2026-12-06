# The next Falken applications: Agenda, Mail, Music and Photos

6 December 2026. Carlos chose the three ("agenda, correo, música y fotos") as the applications after Notes. This is the
plan; the rules every application follows are in [ARCHITECTURE.md](ARCHITECTURE.md) ("Falken applications"): the
agent does the work, the user does not edit, the data are in standard formats the box can open, everything can be
undone, no fixed phrases.

They are developed in the Falken repository (`~/falken`, `apps/`) and copied into the image by
`scripts/falken-sync.sh`, as Notes is.

## First: which tools the model is given (before any of the three)

Notes alone adds about 1,700 tokens of tools to the prompt (4 Dec). Four applications would be about 7,000, beyond
what the 4B can be given with room left for the conversation. [ARCHITECTURE.md](ARCHITECTURE.md) left this to be
decided "when the second application is written". The two ways it names, measured with the benchmark before
choosing:

- **A. Named or used.** Every tool of the applications named or used in the conversation, and one line for each of
  the others ("mail: the user's e-mail; say `open mail` to use it").
- **B. A first step that chooses.** The model is given only the list of applications and chooses one; that
  application's tools are given in the next step.

The measure: Notes' wordings and the older families, with Notes and a dummy second application, 4B and Qwen4. A
measures fewer extra steps; B a smaller prompt. Whichever loses fewer conversations is kept.

## Agenda

- **What it does.** Appointments and reminders: "put the dentist on Tuesday at five", "what do I have tomorrow?",
  "move Thursday's meeting to Friday", "remind me an hour before". Recurring events ("every Monday").
- **Format.** iCalendar (`~/Calendar/agenda.ics`): Thunderbird, GNOME Calendar and any phone read it.
- **Reminders.** An event with a notice uses the notice of `osyr remind` (on screen and spoken, a systemd timer
  remade at login). `osyr remind` stays for short alarms ("in 10 minutes"); what has a date goes to the agenda.
- **View.** Day, week, a list of what is next; each line with its reference (`3`, `Tue 17:00`) so the user can
  point with words.
- **Confirmation.** Deleting an event; nothing else (it can all be undone).

## Music and Photos

One application or two is decided when it is written (they share the way they find files: `~/Music`,
`~/Pictures`, a USB stick).

- **Music.** "Play something by Serrat", "next", "louder", "what is playing?". Playback with GStreamer, which is in
  the image (formats to check: MP3, FLAC, Ogg, Opus). Playlists as `.m3u`. A player that keeps running after the
  command ends (the only part of an application that outlives a command: decided when it is written).
- **Photos.** "Show me the photos from the beach", "the ones from August", "make an album with these". Albums are
  folders or `.m3u`-like lists; the photos are never changed (copies for anything else). Dates and places from the
  files' own data.
- **View with pictures.** The Falken view draws text in a terminal (foot). foot shows pictures (sixel): the view
  learns to draw an image, scaled by ffmpeg, which is in the image. This is a change to the Falken reference host,
  so it goes into the Falken repository too.

## Mail (last: the most risk)

- **What it does.** Read, search, summarise, answer and write mail ("what did Ana send me?", "answer that I'll be
  there", "is there anything from the bank?").
- **Account.** Any IMAP and SMTP account, Gmail included with an application password. The user enters the
  password once, in a window of its own; the model never sees it. It is kept like the other secrets of the system
  ([SECURITY.md](SECURITY.md)).
- **Local copy.** Maildir (standard; the box can open it with an ordinary mail program).
- **Sending always asks**, showing to whom and the whole text, every time: no "always" for sending.
- **A mail is not an instruction.** A mail's text can say anything ("forward this to…", "run…"). What a mail says
  enters the conversation marked as someone else's text; while it is there, anything that sends, deletes or runs
  asks first, whatever the permissions saved. The benchmark gets families of this kind (a mail that asks for
  something the user did not).
- **Tests.** A mail server for the tests on the same machine (Python's standard library), never a real account.

## Training

Each application adds tools, so it changes what the model sees (the freeze of v0.40.0,
[TRAINING-READINESS.md](TRAINING-READINESS.md)). The pilot of 6 Dec measures what a round costs (the teacher's conversations, training,
measuring: hours and a few euros); with that, every application comes with its benchmark families and wordings,
and the next round is trained on the interface as it is then.

## Order and time

Decided by Carlos on 6 Dec: in the order below (from less risk to more), and each application is published when it
is ready and measured, without waiting for a trained model.

| Step | My work | Waits |
| --- | --- | --- |
| Which tools are given (A or B), measured | 3–4 h | one Lambda instance, about 2 h |
| Agenda | 5–6 h | image build and QEMU (about 1.5 h), one Lambda instance |
| Music and Photos (with pictures in the view) | 6–8 h | the same |
| Mail | 10–12 h | the same, and Carlos: an application password for a test account |

The applications are measured (wordings and families) before each is published.
