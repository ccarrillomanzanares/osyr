---
id: voice
title: Voice: listening, speaking and conversation
short: Voice
summary: Push to talk, dictation and the hands-free conversation: recording with PipeWire, whisper.cpp for the words, Piper voices through sherpa-onnx for the answers.
order: 130
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/audio.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py
  - board/osyr/rootfs-overlay/usr/bin/osyr-voice
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-say-piper
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-speak-done
  - board/osyr/rootfs-overlay/usr/share/osyr/pipewire/talk-echo-cancel.conf
  - board/osyr/rootfs-overlay/etc/security/limits.d/osyr-audio.conf
  - package/whisper-cpp/
  - package/sherpa-onnx/
  - package/alsa-ucm-conf/
  - package/sof-bin/
commands: [audio]
commit: 1bdfbf54
---

## Why this piece exists {#why}

OSYR is meant for people who may not want to type. So the assistant can be spoken to and can speak back. Two rules shape
all of the code:

- **Speech never leaves the computer.** Recognition (sound to text) and synthesis (text to sound) always run locally,
  also when the chat's model is an outside provider: only the text goes to it (see the header of
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}}). Audio is not saved.
- **It must work on a slow, old computer.** Much of the code is about not starving a four-core processor: one
  transcription at a time, models kept loaded, low priorities, measuring the computer and choosing a lighter way.

There are three ways to talk, and one way to listen to the answer.

| Way | How you start it | What happens to your words |
| --- | --- | --- |
| Push to talk | hold **Super+Space**, speak, release | the text goes to the open chat as if you had typed it |
| Dictation | hold **Super+Ctrl+Space**, speak, release | the text is typed into the window that has the focus |
| Conversation | **Super+Alt+Space**, or `/talk` in the chat | hands free: the chat listens all the time and answers aloud |
| (the chat's `/voice`) | type `/voice`, speak, press Enter | like push to talk, but it records until Enter |

The three keys are set in {{file:board/osyr/rootfs-overlay/etc/sway/config}} and all call the program
{{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} (see [[desktop]] for how [[glossary#sway|sway]] binds keys).

## The pieces {#pieces}

| Piece | What it is |
| --- | --- |
| **PipeWire** | the sound server of the system. Every recording and playing goes through it (`pw-record`, `pw-play`). |
| **whisper.cpp** (`whisper-cli`, `whisper-server`) | turns speech into text. Built by {{dir:package/whisper-cpp/}}, installed in `/opt/whisper`. |
| **Piper** voices, run by **sherpa-onnx** | turn text into natural speech. Built by {{dir:package/sherpa-onnx/}}, which installs only the `sherpa-onnx-offline-tts` program and its library. |
| **espeak** | a small robotic voice: the fallback for a language with no Piper voice, and the "fast" voice. |
| **Echo canceller** | a PipeWire module that removes the assistant's own voice from what the microphone hears. |

Two packages only make the hardware work: {{dir:package/sof-bin/}} installs Intel's audio firmware (SOF) into
`/lib/firmware/intel`, and {{dir:package/alsa-ucm-conf/}} installs the ALSA UCM profiles (the descriptions that tell
the system how a laptop's sound chip is wired). Without them some computers show no microphone.

The whisper package carries one patch, `0001-server-listen-on-a-unix-socket.patch`: the stock `whisper-server`
listens on a TCP port that any local user or web page could reach, and has a `/load` request that could swap the model.
The patch adds `--unix PATH`: a socket only its owner can open, with no `/load` and no static files.

## Push to talk, step by step {#ptt}

The program {{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} has these commands: `start`, `stop`, `dictate`,
`talk`, `transcribe FILE` (for tests) and `serve`. Every press is one process, started by sway.

1. **Key down: `osyr-voice start`.** `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}})
   allows one recording at a time. `voice.start()` starts `pw-record` at 16 kHz, mono, 16-bit and writes its process
   number in a pid file in the runtime folder (`/run/user/<uid>`). Only then does it silence OSYR's own voice
   (`stop_speaking`): the comments say that on a slow computer everything that can wait goes after the recorder.
2. **Whisper starts loading while you speak.** `ensure_server()` starts `osyr-voice serve` in the background. That
   process ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#serve}}) runs `whisper-server` on a socket in
   the runtime folder, with the model loaded, and keeps it for `IDLE_S` (300 seconds) after the last press. It uses
   all cores but one (at most 4: `threads()`) at nice 4, so the sound server keeps a core and the local model is
   not starved. If conversation mode already has a server running, that one is used.
3. **Key up: `osyr-voice stop`.** `ptt.stop()` stops the recorder. A recording shorter than `MIN_SECONDS` (0.6 s,
   in `voice.py`) is dropped. If the release ran before the press had even started the recorder (a very quick tap),
   a mark file `osyr-voice.released` tells the press to give up.
4. **Wait for your turn.** `ptt.queue()` gives each transcription a ticket and serves them in order, one at a
   time. The comment gives the reason: two `whisper-cli` at four threads on four cores took 31 s and 20 s for 2 s of
   speech that alone takes 5 s.
5. **Transcribe.** `voice.whisper()` uses the loaded server if there is one, else runs `whisper-cli` (which loads the
   model each time). It cuts whisper's audio context to the length of the clip (`fit_ctx` in `talk.py`; whisper
   otherwise always encodes 30 seconds) and turns off its temperature fallback, which turned a loop into 36-56 s.
6. **Choose the language.** `voice.transcribe_()` follows this order: the language you set with
   `osyr audio voice language`; else the one whisper was last sure of (`heard` in `voice.json`) or the system's; for a
   clip shorter than `SHORT` (5 s), or on a computer measured slow, that language is given directly. A longer clip is detected, and read again in the
   expected language when whisper is not sure of another one. With `osyr audio voice detect on`, every sentence is
   detected and answered in its own language.
7. **Deliver.** `voice.deliver()` writes `{"text", "lang"}` to `osyr-chat.inbox` in the runtime folder and sends
   `SIGUSR1` to the chat (its pid is in `osyr-chat.pid`). If an earlier message was not read yet, the new words are
   added after it. If no chat is open, you hear "No chat window is open." ([[assistant]] explains what the chat does
   with it; [[when-you-speak]] follows the whole path.)

Each press leaves one line in the tool log (`voice start`, `voice stop`) with numbers and fixed words, never the words
you said: how long the key was held against the audio kept, time to the first audio, which whisper answered, the
queue wait. Codes such as `SHORT`, `RECORDER_DIED`, `NOTHING_HEARD`, `TRANSCRIBE_FAILED`, `NO_CHAT` say how it ended.

:::note
If transcription took over `SLOW` (15 s, in `voice.py`), a notice tells you once that `osyr audio voice listen fast`
exists: the "fast" model (whisper base, 60 MB, downloaded to your folder and checked by SHA-256) is about twice as
fast with more mistakes. The default is the model in the image (whisper small).
:::

## Dictation {#dictation}

`osyr-voice dictate` does steps 3 to 6 and then types the text with `wtype` into the focused window instead of
delivering it to the chat (`dictate()` in `osyr-voice`). Nothing is delivered if the text is empty (`NOTHING_HEARD`).

## Speaking: `voice.speak()` {#speak}

Any part of OSYR that needs to say something calls `speak()` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#speak}}: the chat's answers, reminders, battery warnings.
It never blocks. What it does:

- **Skips** if push to talk is recording (`VOICE_MIC_OPEN`): the microphone must not hear OSYR.
- **Picks the engine** with `tts_engine()`: [[glossary#piper|Piper]] if the language has a voice in `/usr/share/osyr/models/piper/<lang>`
  and the person's choice (`osyr audio voice engine auto|natural|fast`) allows it; in `auto`, [[glossary#espeak|espeak]] is used when
  conversation mode measured Piper as too slow here (`TTS_SLOW_S`, `TTS_SLOW_RTF` in `talk.py`).
- **Starts one voice process group** and records it in `.../osyr/speaking`. A new voice cuts the older ones
  (`stop_speaking`), except a notice (`wait=True`), which waits up to `WAIT_MAX` (30 s) for the current voice.
- **With Piper**, the answer is cut into sentences (`sentences()`) and written to a file, and
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-say-piper}} reads them one by one: while one plays through `pw-play`,
  the next is synthesised, so speech starts in a couple of seconds even for a long answer. A sentence that
  plays far too long (a sound card that stops taking samples) is cut by `timeout`.
- **With espeak**, the text is never on a command line (any user could read it in `/proc`): it is written to a
  private file, opened, and the file is deleted before the voice starts.
- **When the voice ends**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-speak-done}} writes one line to the tool
  log (engine, language, time, exit code, the tail of the errors but never the spoken text) and, on failure, leaves a word
  so that the chat tells the person once ("The voice (piper/espeak) could not speak").

## Conversation mode {#talk}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}} is the largest file of this piece (about 3,300 lines).
The chat process owns it: `Talk` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py#Talk}}) is turned on and
off only by the person. `Talk._start()` does this, in order:

1. If a call uses the microphone, it does not start (calls take the microphone, see [[calls]]).
2. It stops push to talk's loaded whisper (two models would not fit in a small computer's memory).
3. **Speed check** (`speed_check`): it transcribes a test sentence and keeps the result in `talk-speed.json`
   (in `~/.local/state/osyr`). Up to `FAST_ENOUGH` (3.5 s) the image's model is used; slower than `TOO_SLOW` (6 s)
   with every model, the mode is not offered and says to use push to talk. The same measure picks the model
   for push to talk (`voice.chosen_model()`) and tells whether Piper is too slow.
4. It starts its own `whisper-server` (class `Stt`) on a socket with mode 0600.
5. It chooses whether to use the echo canceller (`choose_echo`): on, unless you set it off or the computer was
   measured slow; then it talks without the canceller and does not listen while it speaks ("light" mode).
6. It starts the **echo canceller** (class `EchoCancel`): `pipewire -c talk-echo-cancel.conf`, a [[glossary#pipewire|PipeWire]] client of its
   own, at nice -11 (see below). The chat then records from `osyr-talk-source` and plays its voice to `osyr-talk-sink`,
   so the canceller can remove the voice from the microphone and you can talk over the assistant.
7. It opens the microphone: `pw-record --raw` into a pipe (no file), and starts two threads: the listener and a
   watchdog.

The listener cuts the stream of 20 ms frames into utterances with `Vad`, a small voice detector: a frame is
"voiced" when it is 10 dB over a noise floor that follows the room, and speech starts when 6 of the last 10 frames
are. An utterance ends after `END_MS` (700 ms) of silence, or is cut at a pause at `MAX_S` (20 s). Sounds with no voice in
them (typing, knocks, a cough) are let go without calling whisper (`voice_seconds` looks for a pitch that lasts
as long as a vowel). Then `Talk._heard()` transcribes, drops hallucinations and loops, drops what is the assistant's
own voice coming back (`echo_of`), and holds back a sentence ending in a word such as "the" or "de" for `HOLD_S` (2.5 s)
to join the rest. Only then does it deliver the text to the chat.

When you speak over the answer (**barge-in**), `barge_in()` cuts the voice at once; the model's answer stops at its next
piece. The answer is spoken sentence by sentence as the model writes it (`Sentences`, `Speaker`).

The watchdog turns the mode off after `IDLE_S` (300 s) without speech, when the microphone stalls, or when the echo
canceller dies, always saying why. When a call starts, `pause_for_call()` lets the microphone go and the mode
comes back by itself when the call ends.

## The echo canceller's configuration {#echo}

{{file:board/osyr/rootfs-overlay/usr/share/osyr/pipewire/talk-echo-cancel.conf}} loads PipeWire's
`libpipewire-module-echo-cancel` with the webrtc library. The file's comments hold the lessons: the cycle is set
to 1920 samples at 48 kHz (40 ms) because PipeWire's default rounding gave a choppy voice on the test laptop; automatic
gain is off because it turned a quiet room up to the loudness of a voice. Its nodes are never the session's
default microphone. If the webrtc plugin is missing, `Talk` does not start it and raises the detector's threshold
instead. Calls use a copy with other node names ([[calls]]).

{{file:board/osyr/rootfs-overlay/etc/security/limits.d/osyr-audio.conf}} lets the people of the group `osyr-people`
(and the USB stick's `osyr`) lower the niceness of a process to -11, which is where the canceller runs, as PipeWire
does. It never grants realtime priority.

## The microphone's level {#miclevel}

A microphone set too loud makes **clipped** sound (peaks cut flat), and whisper reads that as nothing. The report that led to
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}} was a computer whose microphone boost and capture gain
were at the maximum: 12-16 % of the frames clipped. The module reads and changes the sound card's own gain through
`amixer`, or the PipeWire source's volume. In conversation mode, when two seconds of speech have more than
`CLIP_HIGH` (2 %) of their frames clipped, it lowers the gain one step and measures again, never below a floor; the
person is told once. After a push-to-talk recording `review_wav()` does the same, at most one step per recording, and a
notice says so. Levels are kept per microphone in `~/.local/state/osyr/mic-level.json`; only a level the person chose
(`osyr audio mic level`) is put back at the session's start (a line of the sway config) and when conversation mode
starts.
A source with no ALSA card under it (Bluetooth, virtual) is left alone.

## The `osyr audio` command {#audio}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/audio.py}} registers `osyr audio` (`register()`); it reads the state with
`pw-dump` and changes volume with `wpctl`. Maximum volume is 100 %.

| Command | What it does |
| --- | --- |
| `osyr audio status` | the output and microphone in use and their volume |
| `osyr audio volume [up\|down\|0-100] [--mic]` | show or set the volume (steps of 5) |
| `osyr audio mute [on\|off\|toggle] [--mic]` | mute the output (or the microphone) |
| `osyr audio mic [mute\|unmute\|level\|check]` | the microphone: mute it, set the card's gain (`low`, `medium`, `high`, a percentage, `auto`), or record a few seconds and judge the sound |
| `osyr audio test [text]` | say a test sentence with espeak |
| `osyr audio voice status` | voice, speaker, listening mode, engine in use |
| `osyr audio voice speaker N` | which speaker of the language's Piper voice reads aloud |
| `osyr audio voice language CODE\|auto` | the language you speak |
| `osyr audio voice engine auto\|natural\|fast` | Piper or espeak |
| `osyr audio voice listen fast\|accurate` | whisper base (downloaded) or small |
| `osyr audio voice echo on\|off\|auto` | the echo canceller in conversation mode |
| `osyr audio voice interrupt on\|off` | whether speaking over the voice stops it |
| `osyr audio voice detect on\|off` | detect the language of each sentence |

Choices are saved in `~/.config/osyr/voice.json` (`PREFS` in `voice.py`). Failures are `Result` objects with codes
such as `AUDIO_NO_SERVICE`, `AUDIO_NO_DEVICE`, `AUDIO_BAD_LEVEL`, `VOICE_NO_PIPER`, `VOICE_BAD_SPEAKER`,
`VOICE_DOWNLOAD_FAILED` (see [[osyr-cli]]).

## What this does not do {#limits}

- It does not listen all the time: push to talk and conversation are started by the person. Nothing wakes it by a word.
- Conversation mode has no wake word and goes off after five minutes without speech.
- While push to talk records, OSYR stays silent; a very quick tap records nothing.
- Recognition quality depends on the model: the "fast" model makes more mistakes.
