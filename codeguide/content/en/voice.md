---
id: voice
title: Voice: listening, speaking and conversation
short: Voice
summary: Push to talk, dictation and the hands-free conversation: recording with PipeWire, Cohere Transcribe 2.0 Nano (run by llama.cpp's server) for the words, Piper voices through sherpa-onnx for the answers.
order: 130
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/audio.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py
  - board/osyr/rootfs-overlay/usr/bin/osyr-voice
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-say-piper
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-speak-done
  - board/osyr/rootfs-overlay/usr/share/osyr/pipewire/talk-echo-cancel.conf
  - board/osyr/rootfs-overlay/etc/security/limits.d/osyr-audio.conf
  - package/llama-cpp-asr/
  - package/sherpa-onnx/
  - package/alsa-ucm-conf/
  - package/sof-bin/
commands: [audio]
commit: 6356ef9a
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
They work over any window, without going to the chat; a fourth key, Super+A, opens a floating prompt for a person who
cannot speak or hear. What the assistant does with the window in front, and that prompt, are in [[voice-anywhere]].

## The pieces {#pieces}

| Piece | What it is |
| --- | --- |
| **PipeWire** | the sound server of the system. Every recording and playing goes through it (`pw-record`, `pw-play`). |
| **Cohere Transcribe 2.0 Nano**, run by `asr-server` | turns speech into text. The server is llama.cpp's `llama-server` v1.2.0, built by {{dir:package/llama-cpp-asr/}} and installed as `/opt/asr/bin/asr-server`. The model is two files in `/usr/share/osyr/models/stt`: the decoder (Q4_K_M, 54 MB) and the audio encoder (`mmproj-*.gguf`, 383 MB). Licence: Apache-2.0. |
| **Piper** voices, run by **sherpa-onnx** | turn text into natural speech. Built by {{dir:package/sherpa-onnx/}}, which installs only the `sherpa-onnx-offline-tts` program and its library. |
| **espeak** | a small robotic voice: the fallback for a language with no Piper voice, and the "fast" voice. |
| **Echo canceller** | a PipeWire module that removes the assistant's own voice from what the microphone hears. |

Two packages only make the hardware work: {{dir:package/sof-bin/}} installs Intel's audio firmware (SOF) into
`/lib/firmware/intel`, and {{dir:package/alsa-ucm-conf/}} installs the ALSA UCM profiles (the descriptions that tell
the system how a laptop's sound chip is wired). Without them some computers show no microphone.

The recogniser has no patch. The package {{dir:package/llama-cpp-asr/}} builds only the server (`--target llama-server`), on the CPU, with
its own copy of ggml (the library that does the maths) and every CPU variant in `/opt/asr/lib`, so one image runs on an old and on a new
processor. It is a second llama.cpp because the assistant's one is older (see [[model-server]]) and Cohere Transcribe needs v1.2.0; its
libraries would clash with the assistant's in `/usr/lib`, so it has its own folder. Its build leaves out the web page, downloads, HTTPS and
subprocesses. At run time `talk.asr_argv()` starts it with `--host` set to a Unix socket, `--no-webui --no-slots --offline` and one
request at a time (`-np 1`), and `talk.asr_env()` gives it a clean environment (llama.cpp reads options from `LLAMA_ARG_*` variables). The
socket is created with mode 0600, in a folder that is 0700, so no other user and no web page can reach it. The server also starts with an OOM score of 500 (`STT_OOM_ADJ`), so that when memory runs out it goes before the person's session, as the assistant's model does.

The model understands 14 languages, six of them OSYR's: Spanish, English, French, German, Italian and Portuguese. It does not understand
Catalan; see [[voice#catalan]].

## Push to talk, step by step {#ptt}

The program {{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} has these commands: `start`, `stop`, `dictate`,
`talk`, `ask` (Super+A, [[voice-anywhere#prompt]]), `transcribe FILE` (for tests) and `serve`. Every press is one process, started by sway.

1. **Key down: `osyr-voice start`.** `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}})
   allows one recording at a time. `voice.start()` starts `pw-record` at 16 kHz, mono, 16-bit and writes its process
   number in a pid file. The recording, that pid file and the press marks live in the **hidden** part of the runtime
   folder, `$XDG_RUNTIME_DIR/osyr/` (made 0700 by `voice.private_dir`), written 0600 and read without following links
   (`voice.write_private`, `read_private`), so that a command the assistant runs cannot plant or replace the voice
   about to be understood. Only then does it silence OSYR's own voice
   (`stop_speaking`): the comments say that on a slow computer everything that can wait goes after the recorder.
   The press also sends the chat a signal (`FRONT_SIGNAL`) so that it records which window was in front
   ([[voice-anywhere#front]]).
2. **The recogniser starts loading while you speak.** `ensure_server()` starts `osyr-voice serve` in the background. That
   process ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#serve}}) runs `asr-server` on a socket in
   the runtime folder, with the model loaded, and keeps it for `IDLE_S` (300 seconds) after the last press. It uses
   all cores but one (at most 4: `threads()`) at nice 4, so the sound server keeps a core and the local model is
   not starved. If conversation mode already has a server running, that one is used.
3. **Key up: `osyr-voice stop`.** `ptt.stop()` stops the recorder. A recording shorter than `MIN_SECONDS` (0.6 s,
   in `voice.py`) is dropped. If the release ran before the press had even started the recorder (a very quick tap),
   a mark file `voice.released` in the same hidden folder tells the press to give up.
4. **Wait for your turn.** `ptt.queue()` gives each transcription a ticket and serves them in order, one at a
   time. The comment gives the reason: two separate readings at four threads on four cores took 31 s and 20 s for 2 s of
   speech that alone takes 5 s.
5. **Transcribe.** `voice.recognise()` uses the loaded server if there is one (`ptt.transcribe_with_server`). If none could be had, it starts
   a server of its own for this one reading and ends it afterwards (`ptt.transcribe_own`: slower, because the model loads first). Either
   way the request goes through `Stt` in `talk.py`: it posts the sound as a WAV to `/v1/audio/transcriptions` with temperature 0, and
   audio longer than 30 s (`PIECE_S`) is sent in pieces cut at its quietest moments (`pieces()`). A text that repeats itself more than
   anyone speaks is said once (`looping`, `unloop`). A piece with **no voice** in it is not sent at all (`talk.has_speech`: a pitch that lasts
   `VOICE_MIN_S`, or `WHISPER_S`, 0.3 s, of sound over the room and over `SILENT_DB`, -60 dBFS, which covers whispering). The reason is that
   Cohere Transcribe invents a sentence for silence: 3 s of the digital zeros of a muted microphone came back as a full English sentence.
   `Stt.transcribe` skips such pieces and counts them in `stt.silent`. `recognise()` starts a server of its own only when the loaded one
   went away (`OSError`, `http.client.HTTPException`); a server that is busy past the timeout, or that answered with an error, raises instead,
   because a second 490 MB server beside it would only make things worse.
6. **Choose the language.** `voice.transcribe_()` follows this order: the language you set with
   `osyr audio voice language` is given to the model. With none set, a recording shorter than `SHORT_HINT_S` (3 s) is read in the expected
   language (the one heard last, or the system's), because short cuts read without a language came out worse. A longer one is read without
   a language and the language is guessed from the words (`voice.guess_language`: common words and telling letters of each of the seven
   languages; it needs `GUESS_MIN` words and a lead of `GUESS_SURE`, 0.3). When the guess is not clear, the expected language is used.
   The language heard is remembered (`heard` in `voice.json`) only after two readings in a row of at least `HEARD_WORDS` (6) words in it
   (`voice.remember_heard`), so one misread noise never changes it. With `osyr audio voice detect on`, every sentence is guessed and
   answered in its own language. If the language is Catalan, nothing is transcribed: see [[voice#catalan]].
7. **Deliver.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#deliver}} writes `{"text", "lang"}` to
   `$XDG_RUNTIME_DIR/osyr/chat.inbox` and sends `SIGUSR1` to the chat (its pid is in `osyr/chat.pid` there). The inbox
   is written as a new private file renamed into place (`inbox_put`); the chat takes it by renaming it first and reads
   only a plain file of the user's with one name, at most `INBOX_MAX` (64 KB) (`inbox_take`). Until v0.70.0 the inbox
   sat at the top of the runtime folder, where any program of the person could write words the chat took as spoken. If an earlier message was not read yet, the new words are
   added after it. If no chat is open, you hear "No chat window is open." ([[assistant]] explains what the chat does
   with it; [[when-you-speak]] follows the whole path.)

Each press leaves one line in the tool log (`voice start`, `voice stop`) with numbers and fixed words, never the words
you said: how long the key was held against the audio kept, time to the first audio, which server answered, the
queue wait. Codes such as `SHORT`, `RECORDER_DIED`, `NOTHING_HEARD`, `TRANSCRIBE_FAILED`, `NO_CHAT` say how it ended.

:::note
Until v0.63.0 the recogniser was whisper.cpp, with a "fast" and an "accurate" model. Cohere Transcribe was both faster and far more
accurate on the test laptop, so there is one model now and nothing to choose.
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
  conversation mode measured Piper as too slow here (see "Is the natural voice too slow here?" below).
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

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}} is the largest file of this piece (about 4,000 lines).
The chat process owns it: `Talk` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py#Talk}}) is turned on and
off only by the person. `Talk._start()` does this, in order:

1. If a call uses the microphone, it does not start (calls take the microphone, see [[calls]]).
2. It stops push to talk's loaded server (two models would not fit in a small computer's memory).
3. **Language check.** If the language to listen in is Catalan (`unheard_language`), it does not start and says so plainly
   ([[voice#catalan]]).
4. **Speed check** (`speed_check`): it transcribes a test sentence with the image's model and keeps the result in `talk-speed.json`
   (in `~/.local/state/osyr`). Slower than `TOO_SLOW` (6 s, measured twice), the mode is not offered and says to use push to talk.
   The same check tells whether Piper is too slow.
5. It starts its own `asr-server` (class `Stt`) on a socket with mode 0600.
6. It chooses whether to use the echo canceller (`choose_echo`): on, unless you set it off or the computer was
   measured slow; then it talks without the canceller and does not listen while it speaks ("light" mode).
7. It starts the **echo canceller** (class `EchoCancel`): `pipewire -c talk-echo-cancel.conf`, a [[glossary#pipewire|PipeWire]] client of its
   own, at nice -11 (see below). The chat then records from `osyr-talk-source` and plays its voice to `osyr-talk-sink`,
   so the canceller can remove the voice from the microphone and you can talk over the assistant.
8. It opens the microphone: `pw-record --raw` into a pipe (no file), and starts two threads: the listener and a
   watchdog.

The listener cuts the stream of 20 ms frames into utterances with `Vad`, a small voice detector: a frame is
"voiced" when it is 10 dB over a noise floor that follows the room, and speech starts when 6 of the last 10 frames
are. An utterance ends after `END_MS` (700 ms) of silence, or is cut at a pause at `MAX_S` (20 s). Sounds with no voice in
them (typing, knocks, a cough) are let go without calling the recogniser (`voice_seconds` looks for a pitch that lasts
as long as a vowel; `has_speech` also lets a whisper through, but never digital silence, a hiss or a hum). A clip of 2.5 s or more with under 0.5 s of voice is let go too (`sparse`, `SPARSE_CLIP_S`, `SPARSE_VOICE_S`; the voice is counted once, by the listener): a pitch blip in a long noise, not a word. Real short answers in a quiet room are clips of 0.5-1.2 s, and 1.5-2.3 s with a breath or keys right after the word, so the limit sits above that; a word followed by 2 s or more of keys would be let go too (accepted; every utterance is traced with `voice_s` and `peak_over_floor_db`, and a clip that cut the assistant's speech is never judged this way). Then `Talk._heard()` transcribes,
drops hallucinations and loops (text in a script of no language OSYR listens to, such as `うん。`, is dropped by `OTHER_SCRIPT` in `clean_text`; and in conversation mode only, a text of which at least half of the words have a letter outside the seven project languages' alphabets (`word_counts`, an allow-list, `PROJECT_LETTERS`; "Mày ơi" 1 of 2 and Greek are dropped, "llama a Bjørn" 1 of 3 is kept whole; a foreign name said alone is dropped too, accepted); push to talk and meetings do not use it)),
drops a text with too many words for the little voice there was (`invented`: more than `WORDS_FREE`, 3, plus `WORDS_PER_VOICED_S`, 12, per second
of voice: it replaced a guard that used the recogniser's own confidence, which this server does not give), drops what is the assistant's
own voice coming back (`echo_of`), and holds back a sentence ending in a word such as "the" or "de" for `HOLD_S` (2.5 s)
to join the rest. Only then does it deliver the text to the chat.

Two more rules keep the mode from answering what was no request, or from staying silently deaf:

- **Background sounds.** If the whole utterance is a listener's sound or a "go on" word (`mhm`, `uh huh`, `aha`, `ajá`, and in English `right right`, `i see`, `got it`: the `BACKCHANNEL` sets, checked by `backchannel()`), it is let go in silence and only traced as noise with the reason `backchannel`. Words that answer a question (yes, sí, vale, ok...) are never in the sets. It counts as an answer, and goes through, while the assistant is waiting for one: `Talk.asked()` is true for `ASK_WINDOW_S` (120 s) after a reply that ended in a question (`_note_reply` looks at each sentence the assistant says).
- **"I cannot hear you well".** Utterances that had voice in them and still came to nothing (the reasons in `REJECT_REASONS`: `no words`, `unclear`, `sparse voice`) are counted in a row by `Talk._rejected()`; a kept utterance resets the count. Never a key click, a knock, words invented for a hum or a backchannel: those say nothing about the microphone. After `DEAF_RUN` (3) in a row, or 2 in a row when the first of them was `DEAF_PAIR_S` (20 s) or more ago, `Talk._tell_deaf()` shows and says, once per conversation, that the person is not heard well, with the name of the microphone in use. If there is another microphone, it adds how to change: for a headset `osyr audio mic use headset`, from a headset back to the computer `osyr audio mic use computer`, otherwise `osyr audio mic list`. The sentences are in the seven languages (`deaf`, `deaf_headset`, `deaf_computer`, `deaf_other` in `WORDS`).

When you speak over the answer (**barge-in**), `barge_in()` cuts the voice at once; the model's answer stops at its next
piece. The answer is spoken sentence by sentence as the model writes it (`Sentences`, `Speaker`).

The watchdog turns the mode off after `IDLE_S` (300 s) without speech, when the microphone stalls, or when the echo
canceller dies, always saying why. When a call starts, `pause_for_call()` lets the microphone go and the mode
comes back by itself when the call ends.

## Which microphone: one rule for every listening {#micpick}

*New in v0.72.0.* In v0.71.0 the rule was "never a headset's microphone by
itself", because recording from it makes the headset switch from music quality to its hands-free profile, and on a real
laptop that switch broke the link once. That rule had a worse effect: a person who muted the headset with its own
button believed OSYR could not hear them, while conversation mode listened with the laptop's microphone. The owner
decided otherwise, and {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py}} is now the one place that
decides which microphone OSYR's own listening uses: conversation mode, push to talk, dictation, the floating prompt, the
microphone check of `osyr audio` and meeting recordings. Calls and screen recordings with a microphone keep their own
choice. The rule, in order ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py#decide}}):

1. **The one the person chose** (`osyr audio mic use`, kept in `voice.json` as `mic`), and nothing else: if it is not
   there, listening does not start and says so (`MicMissing`, code `MIC_MISSING`).
2. **Else a connected headset with a microphone.** Only a real headset counts (`is_headset_node`): WirePlumber's steady
   source `bluez_input.<address>`, not a phone or a player sending its sound here.
3. **Else the default microphone** (or the first real one when the default is not a microphone).

The node is **pinned** for the whole listening: `record_argv()` gives `pw-record` `--target <node>` and
`node.dont-reconnect`, and conversation mode does the same for the echo canceller's capture stream. Without it
WirePlumber moves a stream whose device went away to the default one, silently. A headset is always recorded from its
steady node, and OSYR sets no profile itself: WirePlumber switches the headset to hands-free while the stream is linked and
back to music 2 s after (`micpick.is_headset_profile`, `audio.wait_headset_profile` for the check that waits for the
switch). When the headset's microphone is in use, conversation mode says so at its start, with the warning that the
headset's sound is of lower quality while it listens and that its mute button mutes OSYR.

Push to talk decides through `micpick.target()` and keeps the decision 30 s (`CACHE_S`, in `mic-pick.json` in the hidden
runtime folder), because reading PipeWire before every press would cut the first words; choosing a microphone, or a
headset connecting or leaving, drops it (`forget()`). If the microphone differs from last time, the press says so once.
Conversation mode (`Talk`) looks every 3 s (`LOOK_S`, in its own thread, with `micpick.node_names`): when its
microphone is gone two looks in a row (`LOST_LOOKS`), `Talk.mic_lost` turns the mode off and says so on screen and aloud
in the seven languages, and **never listens with another microphone instead**; a headset that connects later is offered
once, never taken; and a new choice by the person (also made through the assistant) moves the mode once nobody speaks,
reopening only the recorder and the canceller, not the recogniser. A call that pauses the mode brings it back on the
same microphone, or stays off saying it was lost.

The person's side is `osyr audio mic list` (the microphones, numbered, and the one OSYR listens with) and
`osyr audio mic use [auto|headset|computer|<number>]` (see [[voice#audio]]); the assistant's `osyr` tool description in
`osyr-chat` lists both. The logs hold codes only (`MIC_HEADSET`, `MIC_CHOSEN`, `MIC_DEFAULT`, `MIC_MISSING`,
`MIC_UNREADABLE`, `NO_MIC`, `MIC_LOST`), never a headset's address or name (`public()` masks it).

## Is the natural voice too slow here? {#tts-engine}

In `auto`, `tts_engine()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#tts_engine}}) answers `piper` unless a measure says the natural voice is too slow. The measure is `measure_tts()` in `talk.py`: Piper says a short sentence, timed the way conversation mode runs it. It is slow when it takes more than `TTS_SLOW_S` (2.0 s), or more than `TTS_SLOW_RTF` (0.7) of the sentence's own length. (Until 22 Dec 2026 the limits were 1.5 s and 0.5: a laptop whose local model held the CPU kept the robotic voice even with a remote provider, where Piper is fine.) The measure is kept with its conditions, in `talk-speed.json`:

- **Provider.** `provider` is `local` or `remote` (`voice.provider_kind()`): the local model holds the CPU while it works, a remote one does not.
- **Busy CPU.** If the kernel's CPU pressure over the last 10 s (`/proc/pressure/cpu`) is over `BUSY_PRESSURE` (25) before or after a slow reading (`cpu_busy()`), the reading is `uncertain`, never counted as slow, and measured again at the next `/talk`. After `UNCERTAIN_MAX` (3) uncertain readings in a row, the reading counts as it is (`settle_tts`).

`voice.tts_stale()` says when a measure must be taken again (none, uncertain, or taken under another provider than now); `tts_engine()` uses a slow measure only when it is not stale, and else answers Piper. `speed_check` then measures only the voice again, not the speech model. The notice "I use the fast voice..." (`FAST_VOICE`) is told once; it now says what to say to change (`use the natural voice`), and when the natural voice was back and fell back again, it is told again (`_tell_engine`). `osyr audio voice` explains the verdict: `engine_line()` in `audio.py` says which engine speaks, why, how long the short sentence took and when (`voice.tts_measured_when()`), and the one command that changes it.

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

A microphone set too loud makes **clipped** sound (peaks cut flat), and the recogniser reads that as nothing. The report that led to
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}} was a computer whose microphone boost and capture gain
were at the maximum: 12-16 % of the frames clipped. The module reads and changes the sound card's own gain through
`amixer`, or the PipeWire source's volume. In conversation mode, when two seconds of speech have more than
`CLIP_HIGH` (2 %) of their frames clipped, it lowers the gain one step and measures again, never below a floor; the
person is told once. After a push-to-talk recording `review_wav()` does the same, at most one step per recording, and a
notice says so. Levels are kept per microphone in `~/.local/state/osyr/mic-level.json`; only a level the person chose
(`osyr audio mic level`) is put back at the session's start (a line of the sway config) and when conversation mode
starts.
A source with no ALSA card under it (Bluetooth, virtual) is left alone.

Clipping is not the only sign. A report of 22 Dec 2026 (an HP laptop whose built-in microphone was at the card's maximum) showed a microphone so hot that almost every utterance was let go as noise, with nothing clipped in the frames the watch judged. So the watch (`Watch` in `miclevel.py`) also acts on what conversation mode lets go:

- **From what was let go.** `Watch.rejected()` hears of each utterance `Talk` let go as noise or did not understand. `REJECTED_IN_A_ROW` (2) of them in a row, with the room's floor over `HOT_FLOOR_DB` (-50 dBFS) or with clipping, lower the level one step, at most `REJECTED_MAX` (3) steps in all; a kept utterance resets the count (`heard()`).
- **At the start.** `Watch.start_check()`: `Talk` calls it 3 s into a session (frame 150) and, if it took a step, once more 1.5 s later, only while the assistant is silent. If an ALSA card's capture control is at its maximum (`capture_at_max()`: a card after a boot) and the floor is hot, it takes a step (3 dB) each time, `START_STEPS` (2) in all. It does not apply to a Bluetooth headset, a source with no card, or a level the person chose. It sets no ceiling, because nothing clipped, so a person heard too quietly later can have the level raised back.
- **The assistant's own voice does not count as clipping.** A loudspeaker beside the microphone made "21 %" and a "too loud" warning with nobody speaking, so the frames clipped while the assistant speaks (`Talk._speaking()`) are left out and traced apart (`own_voice_clipped_pct`).

## The `osyr audio` command {#audio}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/audio.py}} registers `osyr audio` (`register()`); it reads the state with
`pw-dump` and changes volume with `wpctl`. Maximum volume is 100 %.

| Command | What it does |
| --- | --- |
| `osyr audio status` | the output and microphone in use and their volume, and (v0.72.0) `listening`: the microphone OSYR listens with, why, the choice and how to change it |
| `osyr audio volume [up\|down\|0-100] [--mic]` | show or set the volume (steps of 5) |
| `osyr audio mute [on\|off\|toggle] [--mic]` | mute the output (or the microphone) |
| `osyr audio mic [mute\|unmute\|level\|check]` | the microphone OSYR listens with (not the default one, when they differ; v0.72.0): mute it, set the card's gain (`low`, `medium`, `high`, a percentage, `auto`), or record a few seconds and judge the sound |
| `osyr audio mic list` | (v0.72.0) the microphones, numbered, marking the one OSYR listens with |
| `osyr audio mic use [auto\|headset\|computer\|<number>]` | (v0.72.0) choose the microphone, kept in `voice.json` until changed; alone, it says which one and why |
| `osyr audio test [text]` | say a test sentence with espeak |
| `osyr audio voice status` | voice, speaker, listening mode, engine in use and why (the measure and when it was taken, and the command to change it) |
| `osyr audio voice speaker N` | which speaker of the language's Piper voice reads aloud |
| `osyr audio voice language CODE\|auto` | the language you speak |
| `osyr audio voice engine auto\|natural\|fast` | Piper or espeak |
| `osyr audio voice listen` | no longer a choice: it says there is one model and drops the old saved choice |
| `osyr audio voice echo on\|off\|auto` | the echo canceller in conversation mode |
| `osyr audio voice interrupt on\|off` | whether speaking over the voice stops it |
| `osyr audio voice detect on\|off` | detect the language of each sentence |

Choices are saved in `~/.config/osyr/voice.json` (`PREFS` in `voice.py`). Failures are `Result` objects with codes
such as `AUDIO_NO_SERVICE`, `AUDIO_NO_DEVICE`, `AUDIO_BAD_LEVEL`, `AUDIO_BAD_MIC`, `AUDIO_UNREADABLE`, `VOICE_NO_PIPER`, `VOICE_BAD_SPEAKER`
(see [[osyr-cli]]).

## Catalan is not listened to {#catalan}

Cohere Transcribe does not know Catalan. On the test laptop (17 Dec 2026) 76 % of the words of a Catalan sentence were wrong, read as
Spanish. OSYR does not hide this: `voice.check_heard()` raises `LanguageNotHeard` for a language in `NOT_HEARD` (`("ca",)`), and the
person gets `voice.not_heard_line()`, a sentence in their own language that says it cannot listen in Catalan yet, to type instead or choose
another language, and that it still speaks Catalan. The same happens in push to talk, conversation mode, `osyr audio voice language ca`
(saved, with that line), `osyr audio voice` (status) and meetings (`MEETING_LANGUAGE_NOT_HEARD`, see [[everyday-tools]]).

When Catalan is only a **guess** (no language was set), it is refused only with evidence: `voice.guessed_catalan()` needs `CATALAN_ONLY_MIN` (2)
words that are Catalan and of no other language OSYR knows (`voice.catalan_only`), or an "l·l". A wrong refusal is worse than a missed one:
"Va a ser difícil" is Spanish, and "va" is a word of Spanish, French, Italian and Portuguese too. Without that evidence the expected language is
used.

## What this does not do {#limits}

- It does not listen all the time: push to talk and conversation are started by the person. Nothing wakes it by a word.
- Conversation mode has no wake word and goes off after five minutes without speech.
- While push to talk records, OSYR stays silent; a very quick tap records nothing.
- It cannot listen in Catalan (next section).
