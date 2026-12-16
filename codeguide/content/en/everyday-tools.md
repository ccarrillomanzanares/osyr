---
id: everyday-tools
title: Everyday tools: files, backups, devices and routines
short: Everyday tools
summary: The rest of the osyr command: files and document search, backups, the password vault, archives and PDF forms, network and Bluetooth, disks, printing, scanning, the camera, meetings, routines, schedules, reminders, the brief and translation.
order: 160
kind: piece
status: stub
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py
  - board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.service
  - board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.timer
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/backup.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-prompt
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pdfform.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/bt.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/disk.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-automount
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-automount@.service
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diskwatch
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-diskwatch.service
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/printing.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/scan.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-printer-notice
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-printer-notice@.service
  - board/osyr/rootfs-overlay/etc/systemd/system/ipp-usb.service
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/camera.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetrec
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetwork
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/schedule.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-crontab
  - board/osyr/rootfs-overlay/usr/bin/crontab
  - board/osyr/rootfs-overlay/etc/systemd/system/crond.service
  - board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-cron.conf
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/brief.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py
  - board/osyr/rootfs-overlay/usr/share/osyr/translate/
  - board/osyr/rootfs-overlay/etc/iwd/main.conf
  - board/osyr/rootfs-overlay/etc/systemd/network/
  - board/osyr/rootfs-overlay/etc/systemd/resolved.conf.d/10-osyr.conf
  - board/osyr/rootfs-overlay/etc/cups/
  - board/osyr/rootfs-overlay/etc/avahi/avahi-daemon.conf
  - board/osyr/rootfs-overlay/etc/sane.d/dll.conf
  - board/osyr/rootfs-overlay/etc/ipp-usb/ipp-usb.conf
  - board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-automount.rules
  - board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-printers.rules
  - package/bergamot-translator/
  - package/ipp-usb/
commands: [files, backup, passwords, pdf, net, bt, disk, print, scan, camera, meeting, routine, schedule, remind, brief, translate]
commit: 1bdfbf54
---

:::note
This chapter is not written yet. Its scope is the list of files above and its entry in
codeguide/README.md.
:::
