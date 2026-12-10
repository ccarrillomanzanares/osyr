# Notes from a meeting or a call (`osyr meeting`)

10 Dec 2026 · branch `meetnotes` · the flow the owner approved: record with one key or by asking; transcribe
locally in the background; the assistant summarises by pieces into Notes; action items proposed for the Agenda,
asked before any is added.

## What is built

| Step | How |
|---|---|
| Record | `osyr meeting start [--call] [--lang L] [--max MIN]`, `stop`, and **Super+Alt+M** (`osyr meeting toggle`, hidden from the assistant). `/usr/lib/osyr/osyr-meetrec` runs the recorder, as screen recording does: `pw-record` 16 kHz mono s16 (the path of push to talk); for a call, a pulse null sink of the lowest priority mixes the default output's monitor and the microphone and `parecord` records it (screen recording's mix, its own sink `osyr-meet-mix`). Limit 2 h (240 at most), stops with under 512 MB free. |
| The band | The same red band as screen recording (`osyr-rec`): `osyr-recbar` shows both texts and writes both heartbeats. Without the band nothing is recorded; a band missing for 6 s stops the recording. Texts in the seven languages; a call says CALL and that the others are recorded too. |
| Keep the audio | On stop the WAV's header is written again from its size (a killed recorder leaves 0) and the audio goes to `~/Recordings/meeting-ID.opus` (ffmpeg libopus 24 kbit/s voip, nice 10: about 11 MB an hour; on failure the WAV is copied there). A recorder whose watcher died is ended by the next command (`active()` → `recover()`), and what it recorded is kept and processed. |
| Transcript | `/usr/lib/osyr/osyr-meetwork ID` (one per meeting, a lock), started when the recording ends: nice 19, the image's `whisper-cli` with `voice.model()` (small q5_1, or base if the person chose "listen fast"), threads `min(4, cores/2)`. Chunks of ~120 s cut at the quietest 0.3 s within 8 s of the cut; a chunk that is silence is not sent to whisper. Each chunk's text is a file (`~/.local/share/osyr/meetings/ID/parts/NNNN.json`): `pause` (SIGTERM) stops between chunks, `process` goes on where it was; a failed chunk is tried once more, then the error is kept and shown. Language: `--lang`, else the voice's set language, else whisper's detection on the first chunk with speech, then fixed for the rest. The transcript goes to `~/Recordings/meeting-ID.txt` (0600) with `[mm:ss]` per chunk; the working WAV is deleted then. |
| Summary | Map-reduce with the assistant's model: pieces of 6,000 characters (~1,700 tokens of the 4B) → JSON notes each (points, decisions, actions with who/when as said), joined in groups of 6,000 characters until one request holds them, then a final request for title, summary, decisions and actions, in the meeting's language. The local model on slot 1 (`id_slot`, not the chat's slot 0; `response_format` json_object, thinking off); every piece's answer is kept, so a pause resumes there. A remote provider gets nothing before `process` asks (CONFIRM_REQUIRED naming it) and the yes is recorded for that meeting and provider. |
| Note | `osyr notes create "<Meeting date>: <title>"` (headings Summary, Decisions, Action items, Recording and transcript, in the meeting's language). A title already taken gets " (2)". |
| Agenda | `osyr meeting show` numbers the action items; `osyr meeting agenda [N ...] [--id ID] [--day DAY]` answers CONFIRM_REQUIRED with exactly what will be added (the token is bound to that list); items with no day are skipped and said, unless `--day`; an item added is marked and never added twice. Adds with `osyr agenda add`. |
| Delete | `osyr meeting delete [ID]` asks, then removes the audio, the transcript and the working files; the note stays (said). After `osyr notes delete` of a meeting's note that succeeds, the hint says the recording is still there and how to delete it (asks first). |
| Calls | `--call` only while a call is on (`call.store.in_call`); the question says the others are recorded and that the law may require telling them; on start OSYR speaks "This call is being recorded" in the system language (Piper/espeak); the key alone never records a call (it says to ask the assistant). |
| Chat | One line in the `osyr` tool (+41 tokens of the 4B for the tool's JSON: 998 → 1,039). `stop`, `status`, `list`, `show`, `pause` run without the generic question; `start`, `process`, `agenda`, `delete` ask their own (UNASKED, never "always"). The result of `show` and `list` is other people's words: marked as an application's data (`meetings`): tainting, and for a remote provider only after the yes of F.6. |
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

- Notes from a meeting or a call: press Super+Alt+M (or ask the assistant, which asks first) to record a meeting with the microphone; a red band stays on the screen while it records. Afterwards, in the background and at the lowest priority, OSYR writes down what was said with this computer's speech recognition (in pieces, resumable, with progress: `osyr meeting status`), and the assistant's model summarises it in pieces into a note in Notes: a summary, the decisions and the action items, in the meeting's language (any of OSYR's seven). The action items can go into the agenda, always after a question with the exact list (`osyr meeting agenda`). The recording (Opus, about 11 MB an hour) and the transcript are in `~/Recordings`, and stay on this computer; with a remote AI provider the transcript is sent for the summary only after a yes. A call is recorded only when asked for, after a question, and OSYR says aloud that the call is being recorded. Deleting the meeting's note offers to delete its recording; `osyr meeting delete` deletes it. Help: "Meeting and call notes", with a note on recording other people.

## Open questions for the owner

1. **The spoken notice inside the call.** It is said on the laptop's speaker; the other side hears it only if the
   microphone picks it up (no headset). Sending it into the call (a pulse source mixed into baresip's input) is
   possible but untested here. Do it?
2. **The key during a call** records nothing and says to ask the assistant. Alternative: the key opens the same
   question in a small window.
3. **Keep the WAV** until the summary too (in case the person wants a better transcription later with another
   model)? Today it goes once the transcript is done.
4. **Summary on a slow laptop**: the 4B writes ~5-10 tokens/s; a long meeting is 2 requests per 6,000 characters
   plus the final one. Fine in the background, but it competes with the chat for the model. Pause it while the chat
   is busy?
5. **Who said what** (speaker diarisation) is not done: whisper.cpp's `-tdrz` needs a special model.

## Not verified here

A real recording (pw-record, parecord, the pulse mix and the band on a desktop), the spoken notice, the
summary with the real 4B, the note and agenda in the image. Tests: `tests/meeting_cases.py` (stand-ins for the
recorder, whisper, ffmpeg and the model; the real Notes and Agenda; one real whisper run on a short spoken fixture
when the image is built).
