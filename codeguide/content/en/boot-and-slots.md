---
id: boot-and-slots
title: Boot, GRUB and the two system slots
short: Boot & A/B slots
summary: What runs between the power button and the login: GRUB choosing slot A or B, the kernel, systemd, and the services that prepare the disk and the machine's state.
order: 20
kind: piece
status: stub
files:
  - board/osyr/grub.cfg
  - board/osyr/grub-embed.cfg
  - board/osyr/grub-embed-disk.cfg
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/growroot.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-growroot
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-growroot.service
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/privstate.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-private-state.service
  - board/osyr/rootfs-overlay/usr/bin/osyr-zram
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-zram.service
  - board/osyr/rootfs-overlay/etc/sysctl.d/90-osyr-zram.conf
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-version-sync.service
  - board/osyr/rootfs-overlay/etc/systemd/system/sysinit.target.d/
  - board/osyr/rootfs-overlay/etc/systemd/system/multi-user.target.d/
  - board/osyr/rootfs-overlay/etc/systemd/system/emergency.service.d/
  - board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset
commit: 1bdfbf54
---

:::note
This chapter is not written yet. Its scope is the list of files above and its entry in
codeguide/README.md.
:::
