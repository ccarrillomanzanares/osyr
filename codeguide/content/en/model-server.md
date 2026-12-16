---
id: model-server
title: The local model server and its guard
short: Model server & guard
summary: How llama-server runs the local model under its own account, why every program reaches it through osyr-llama-guard, and how models are chosen, downloaded and measured.
order: 80
kind: piece
status: stub
files:
  - board/osyr/rootfs-overlay/usr/bin/osyr-llama
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-llama-guard
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.socket
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-vision.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-vision-proxy.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-vision-proxy.socket
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-embed.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-embed-proxy.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-embed-proxy.socket
  - board/osyr/rootfs-overlay/etc/osyr/llama.conf
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/gguf.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/advise.py
  - board/osyr/rootfs-overlay/usr/bin/osyr-gpu-probe
  - package/osyr-openblas/
commands: [ai local, ai gpu, ai advise]
commit: 1bdfbf54
---

:::note
This chapter is not written yet. Its scope is the list of files above and its entry in
codeguide/README.md.
:::
