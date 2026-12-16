---
id: assistant
title: The assistant: the chat loop, its tools and its providers
short: The assistant
summary: osyr-chat and the agent core: one turn from your words to the model and back, the fixed tools, the applications' tools, memory, the local model and remote providers.
order: 70
kind: piece
status: stub
files:
  - board/osyr/rootfs-overlay/usr/bin/osyr-chat
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/llamaclient.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/claude.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/memory.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/chatline.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/appcall.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pair.py
  - scripts/pair.html
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/usage.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/look.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/warmup.py
commands: [ai, memory]
commit: 1bdfbf54
---

:::note
This chapter is not written yet. Its scope is the list of files above and its entry in
codeguide/README.md.
:::
