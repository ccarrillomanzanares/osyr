---
id: voice
title: Voice: listening, speaking and conversation
short: Voice
summary: Push to talk, dictation and the hands-free conversation: recording with PipeWire, whisper.cpp for the words, Piper voices through sherpa-onnx for the answers.
order: 130
kind: piece
status: stub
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

:::note
This chapter is not written yet. Its scope is the list of files above and its entry in
codeguide/README.md.
:::
