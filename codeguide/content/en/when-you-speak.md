---
id: when-you-speak
title: What happens when you hold Super+Space and speak
summary: From the key press to the spoken answer: recording, Cohere Transcribe, the chat turn and the Piper voice.
order: 330
kind: journey
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py
  - board/osyr/rootfs-overlay/etc/sway/config
pieces: [voice, voice-anywhere, desktop, assistant]
commit: acf38471
---

This journey is **push to talk**: you hold **Super+Space**, speak, let go, and the assistant answers on the screen and aloud. (Dictation, **Super+Ctrl+Space**, shares
steps 1 to 8 and then types the text instead; the hands-free conversation is a different loop, described in [[voice]].) A chat window must be open, because the text is
delivered to it. The names in bold are the programs that act at each step.

## While you hold the key {#hold}

1. **sway** sees the key. In {{file:board/osyr/rootfs-overlay/etc/sway/config}}, `bindsym --no-repeat $mod+space exec osyr-voice start` runs when the key goes down, and
   `bindsym --release $mod+space exec osyr-voice stop` when it comes up (`--no-repeat` so that holding the key does not start many recorders). See [[desktop]].
2. **osyr-voice start** ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}}) calls `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}}). It allows one recording at a time. If an older recording was started by a key more than
   `LOST_S` (120 s) ago, its release was lost, and it is dropped. It also sends the chat `FRONT_SIGNAL`, so the chat
   records the window you had in front at that moment ([[voice-anywhere#front]]).
3. `voice.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#start}}) starts **pw-record** (16 kHz, mono, 16-bit) writing a WAV in the hidden folder `/run/user/<uid>/osyr/`, and writes its process number in a pid file there; the microphone is the one `micpick.target()` picks: the one you chose, else a connected headset's, else the default, pinned so the recording never moves to another (new in v0.72.0: v0.71.0 had never picked a headset's; [[voice#micpick]]). If the one you chose is not there, the press says so and records nothing.
   Only after that does it silence OSYR's own voice (`stop_speaking`), so the microphone cannot hear the assistant, and asks the bar to show the recording mark.
4. `ptt.ensure_server()` starts **osyr-voice serve** in the background if no recogniser is loaded. That process runs **asr-server** (llama.cpp's server with Cohere Transcribe) on a socket in the runtime folder, so the model loads while you speak.
   If conversation mode already has one, that is used. The server stays for 300 seconds after the last press (`IDLE_S`).

## When you let go {#release}

5. **osyr-voice stop** runs `ptt.stop()`, which stops the recorder with SIGINT (so the WAV is closed properly). A recording shorter than 0.6 s (`MIN_SECONDS`) is thrown away and nothing happens.
   If the release ran so quickly that the press had not yet started the recorder, it leaves a mark file and the press gives up (`RELEASED_FIRST`).
6. A clipped recording lowers the card's gain one step (`mic_review`, from {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}}), with a notice.
7. **The queue.** `voice.transcribe()` takes a ticket (`ptt.queue`): only one transcription runs at a time, in the order asked. If one is already running, a notice says "Still understanding what you said before".
8. **asr-server** reads the sound ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#recognise}}): through the loaded server if it is ready (it waits up to `LOAD_WAIT`, 60 s, for a server still loading), or else through a server started for this one reading. The language comes from your setting
   (`osyr audio voice language`); with none set, it is guessed from the words, falling back to the last language heard or the system's ([[voice]] has the rules). A recording with no voice in it is never sent to the model (it would invent a sentence), and one under 3 s is read in the expected language. Catalan is not listened to: you are told so plainly and nothing is delivered. The result is the text and the language.

## To the chat and back {#chat}

9. **osyr-voice** calls `voice.deliver()`, which writes `{"text", "lang"}` to `chat.inbox` in the hidden folder `/run/user/<uid>/osyr/` and sends the signal SIGUSR1 to **osyr-chat** (its pid is in `chat.pid` there).
   Words already waiting in the inbox are kept: the new ones go after them. With no chat open you only hear "No chat window is open." and the step ends.
10. **osyr-chat** wakes up, reads the inbox (`read_inbox`) and takes the words as your next message. It starts a turn with the spoken language, as if you had typed the line ([[assistant]] describes a turn:
    the model, the tools, the guards). If you were in another window, the turn is **away**: it changes no desktop and
    no focus, and any question it has for you is asked in the floating prompt ([[voice-anywhere]]).
11. As the answer is finished, `answered()` in `osyr-chat` sees that your message was spoken (a spoken language is set) and calls `voice.speak()` with the answer. (In conversation mode the answer was already spoken piece by piece.)

## The spoken answer {#answer}

12. `voice.speak()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#speak}}) first checks that push to talk is not recording again (if it is, it skips and the text stays on screen). It strips markdown marks, picks the engine with `tts_engine`
    (**Piper** if the language has a voice, unless you chose **espeak**, or a measure that is still valid says Piper is too slow on this computer: [[voice#tts-engine]]), and starts one voice in its own process group.
13. With [[glossary#piper|Piper]], **osyr-say-piper** reads the answer sentence by sentence: **sherpa-onnx** writes each sentence as a WAV while **pw-play** plays the one before, so the voice starts within a couple of seconds.
14. When the voice ends, **osyr-speak-done** writes one line to the tool log (engine, language, time and exit code, never the words). If the voice failed, the chat tells you once.

If you press **Super+Space** again while it speaks, step 3 cuts it off at once.

## Where to look next {#next}

- [[voice]] explains each piece in more depth: the queue, the models, the engines, the microphone level.
- [[voice-anywhere]] covers the window in front, the floating prompt (Super+A) and away turns.
- [[calls]] covers what happens when the microphone is needed for a call instead.
