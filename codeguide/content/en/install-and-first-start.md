---
id: install-and-first-start
title: Installing to disk and the first start
short: Install & first start
summary: osyr-install erases a disk and lays out the two system slots and an encrypted /home; osyr-firstboot then asks the language, the network and the model on the first start.
order: 30
kind: piece
status: stub
files:
  - board/osyr/rootfs-overlay/usr/bin/osyr-install
  - board/osyr/rootfs-overlay/usr/bin/osyr-firstboot
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diskcrypt.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/factorypw.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-factory-check
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.path
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.service
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/skel.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-skel-sync
  - board/osyr/rootfs-overlay/usr/share/osyr/skel/
  - board/osyr/rootfs-overlay/home/osyr/
  - board/osyr/rootfs-overlay/etc/login.defs
  - board/osyr/rootfs-overlay/etc/locale.conf
  - board/osyr/rootfs-overlay/etc/vconsole.conf
commit: 1bdfbf54
---

:::note
This chapter is not written yet. Its scope is the list of files above and its entry in
codeguide/README.md.
:::
