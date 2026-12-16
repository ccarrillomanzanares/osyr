---
id: sync-and-sharing
title: Sync between devices and sharing files
short: Sync & sharing
summary: The encrypted sync of one person's devices through the sync server, and sending files to a phone on the home network.
order: 150
kind: piece
status: stub
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/
  - scripts/sync-server.py
  - board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.service
  - board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.timer
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/share.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lan.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-share-port
  - board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-share
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/filekey.py
commands: [sync, share]
commit: 1bdfbf54
---

:::note
This chapter is not written yet. Its scope is the list of files above and its entry in
codeguide/README.md.
:::
