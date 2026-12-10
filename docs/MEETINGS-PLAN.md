# Notes from a meeting or a call (`osyr meeting`)

10 Dec 2026 · branch `meetnotes` · the flow the owner approved: record with one key or by asking; transcribe
locally in the background; the assistant summarises by pieces into Notes; action items proposed for the Agenda,
asked before any is added.

## What is built

| Step | How |
|---|---|
| Record | `osyr meeting start [--call] [--lang L] [--max MIN]`, `stop`, and **Super+Alt+M** (`osyr meeting toggle`, hidden from the assistant and refused by the chat as USER_ONLY: it records without the question; on the locked screen the key is bound to `stop` only and `toggle` refuses to start). `/usr/lib/osyr/osyr-meetrec` runs the recorder, as screen recording does: `pw-record` 16 kHz mono s16 (the path of push to talk); for a call, a pulse null sink of the lowest priority mixes the default output's monitor and the microphone and `parecord` records it (screen recording's mix, its own sink `osyr-meet-mix`). Limit 2 h (240 at most), stops with under 512 MB free. |
| The band | The same red band as screen recording (`osyr-rec`): `osyr-recbar` shows both texts and writes both heartbeats. What is guaranteed: the recording starts only after sway accepted the band and `osyr-recbar` beats, and stops when the heartbeat is older than 6 s. That says sway shows the bar, not that a person sees it: a fullscreen window covers the bar (also for screen recording). So while a meeting records, a notice on mako's overlay layer (app "OSYR recording", no timeout, as the camera's) stays above fullscreen windows; it is closed when the recording ends; whether it was shown is in the `meeting record` trace (`overlay=yes/no`). `osyr-recbar` only reads the state (`bar_text` never recovers: a dead recorder is handed to `osyr-meetwork --recover`, in its own process). Texts in the seven languages; a call says CALL and that the others are recorded too. |
| Keep the audio | On stop the WAV's sizes are written again from the file's size only when they are wrong (0, or more than the file holds: a killed recorder); the header is read chunk by chunk (a LIST chunk before `data` is fine) and the audio goes to `~/Recordings/meeting-ID.opus` (ffmpeg libopus 24 kbit/s voip, nice 10: about 11 MB an hour; on failure the WAV is copied there), 0600; `~/Recordings` is made 0700 when OSYR makes it (one the person has keeps its mode). A recorder whose watcher died is ended by the next command or by `osyr-meetwork --recover` (started by the band's program, which never waits for it), and what it recorded is kept and processed. |
| Transcript | `/usr/lib/osyr/osyr-meetwork ID` (one per meeting, a lock), started when the recording ends: nice 19, the image's `whisper-cli` with `voice.model()` (small q5_1, or base if the person chose "listen fast"), threads `min(4, cores/2)`. Chunks of ~120 s cut at the quietest 0.3 s within 8 s of the cut; a chunk that is silence is not sent to whisper. Each chunk's text is a file (`~/.local/share/osyr/meetings/ID/parts/NNNN.json`): `pause` (SIGTERM) stops between chunks, `process` goes on where it was; a failed chunk is tried once more, then the error is kept and shown. Language: `--lang`, else the voice's set language, else whisper's detection on the first chunk with speech, then fixed for the rest. The transcript goes to `~/Recordings/meeting-ID.txt` (0600) with `[mm:ss]` per chunk; the working WAV is deleted then. |
| Summary | Map-reduce with the assistant's model: pieces of 6,000 characters (~1,700 tokens of the 4B) → JSON notes each (points, decisions, actions with who/when as said), joined in groups of 6,000 characters until one request holds them, then a final request for title, summary, decisions and actions, in the meeting's language. The local model on slot 1 (`id_slot`, not the chat's slot 0; `response_format` json_object, thinking off; a server with one slot is asked again without `id_slot`, as `agent/core.py` does); before each request it waits while llama-server's `/slots` shows another slot at work (the chat), and the wait is in the trace (`waited=`); every piece's answer is kept, so a pause resumes there. A remote provider gets nothing before `process` asks (CONFIRM_REQUIRED naming it) and the yes is recorded for that meeting and provider. |
| Note | `osyr notes create "<Meeting date>: <title>"` (headings Summary, Decisions, Action items, Recording and transcript, in the meeting's language). A title already taken gets " (2)". |
| Agenda | `osyr meeting show` numbers the action items; `osyr meeting agenda [N ...] [--id ID] [--day DAY]` answers CONFIRM_REQUIRED with exactly what will be added (the token is bound to that list); items with no day are skipped and said, unless `--day`; an item added is marked and never added twice. Adds with `osyr agenda add --title=... --when=...` (a title that starts with `--` stays a title). |
| Delete | `osyr meeting delete [ID]` asks, then marks the meeting deleted (`.deleted-ID`: from then on the worker writes nothing for it, and a note it was writing is taken back), stops the worker and waits (10 s, then SIGKILL), and removes the audio, the transcript and the working files; the note stays (said). A meeting is named by its whole id, its number in the list, or a start of its id that fits only one. After `osyr notes delete` of a meeting's note that succeeds, the hint says the recording is still there and how to delete it (asks first). |
| Calls | `--call` records the mix (also a call in a browser, which `call.store.in_call` does not know); the question says the others are recorded and that the law may require telling them; the plain question says so too (a browser call may be on). During an OSYR call `start` is the call path (its question and notice), the key opens a small window (`foot --app-id osyr-meeting-ask`, floating) that asks it, and a room recording stops by itself if an OSYR call starts (reason `call`, a notice). On start OSYR speaks "This call is being recorded" in the system language (Piper/espeak). |
| Chat | One line in the `osyr` tool (+41 tokens of the 4B for the tool's JSON: 998 → 1,039). `stop`, `status`, `list`, `show`, `pause` run without the generic question; `start`, `process`, `agenda`, `delete` ask their own (UNASKED, never "always"). The results of `show`, `list`, `status`, `process`, `agenda` and `delete` carry what the model wrote from other people's words (titles, tasks): marked as an application's data (`meetings`): tainting, and for a remote provider only after the yes of F.6. `toggle` is USER_ONLY. |
| Sleep | `osyr-idle` does not sleep by itself while a meeting records (`RECORDING_MEETING`). |
| Traces | tools.log: `meeting start/stop/...` (the command), `meeting record` (seconds, why it ended, call yes/no, MB), `meeting transcribe` (chunks, silent chunks, audio seconds, real-time factor, language, threads), `meeting summarize` (pieces, counts, local/remote, language), `meeting note`, `meeting work` (ok, fail with its code, crash frames, interrupted when paused). Never words, titles or paths. `osyr-diag` adds `meeting.txt` (`meeting.diag_text()`: phases and counts of the last five). Errors are notices (critical) and stay in `status`. |

## Measured

Whisper small (q5_1) on this VPS (16 vCPU, AVX2, shared with other work: load 9 to 17 during the runs), 4 threads,
chunks of 120 s, 10 minutes of speech made with the image's Piper voices (a meeting read aloud, 0.6 s pauses):

| | audio | took | real-time factor |
|---|---|---|---|
| Spanish (`sharvard`) | 603 s | 293 s | 0.49 |
| English (`libritts_r`) | 603 s | 260 s | 0.43 |

So an hour of meeting is about 26 to 29 minutes of transcription here at nice 0; on the laptop it runs at nice 19
beside the 4B, so it is slower while the chat works. Both transcripts read right (one name misheard: "Louis" →
"Lace"). The AMD A8 without AVX2 read 30 s of Spanish in 102 s (voice.py, 8 Dec): there, an hour would take about
3 to 4 hours. Not measured on a laptop yet.

## Decisions taken here

- An `osyr` space, not a Falken application: recording and transcription are the system's (like screen recording
  and voice); the results go into two applications that exist (Notes, Agenda).
- Opus 24 kbit/s for the kept recording; the WAV only while it is transcribed.
- Chunks of 120 s at the quietest moment rather than whisper's own long-file run: resumable, progress, a pause
  that answers within one chunk.
- The summary runs by itself with the local model (it is the person's own computer and model); with a remote
  provider it waits for a yes.
- The agenda is filled by `osyr meeting agenda` with a confirmation of the exact list, not by the model calling
  `agenda_add` item by item: the yes is the program's, not the model's good behaviour.

## For changes.md (when the release's heading is written)

Not added to `changes.md` here: its newest heading is read as the installed version.

- Notes from a meeting or a call: press Super+Alt+M (or ask the assistant, which asks first) to record a meeting with the microphone; a red band and a red notice show while it records. Afterwards, in the background and at the lowest priority, OSYR writes down what was said with this computer's speech recognition (in pieces, resumable, with progress: `osyr meeting status`), and the assistant's model summarises it in pieces into a note in Notes: a summary, the decisions and the action items, in the meeting's language (any of OSYR's seven). The action items can go into the agenda, always after a question with the exact list (`osyr meeting agenda`). The recording (Opus, about 11 MB an hour) and the transcript are in `~/Recordings`, and stay on this computer; with a remote AI provider the transcript is sent for the summary only after a yes. A call is recorded only when asked for, after a question, and OSYR says aloud that the call is being recorded. Deleting the meeting's note offers to delete its recording; `osyr meeting delete` deletes it. Help: "Meeting and call notes", with a note on recording other people.

## The owner's decisions (10 Dec 2026)

1. **The spoken notice of a call** plays only on the laptop's speaker for now (the other side hears it only if the
   microphone picks it up); sending it into the call is left for later.
2. **The key during a call** opens the question in a small window (built).
3. **The WAV is not kept** after the transcription; the Opus copy is.
4. **The summary waits** while the chat uses the 4B (built: `/slots`).
5. **No speaker separation** (who said what) for now.

## Not verified here

A real recording (pw-record, parecord, the pulse mix, the band and the overlay notice over a fullscreen window on a desktop; the locked and unlocked key bindings in sway), the spoken notice, the window the key opens during a call, `/slots` of the image's llama-server, the
summary with the real 4B, the note and agenda in the image. Tests: `tests/meeting_cases.py` (stand-ins for the
recorder, whisper, ffmpeg and the model; the real Notes and Agenda; one real whisper run on a short spoken fixture
when the image is built).
