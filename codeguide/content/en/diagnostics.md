---
id: diagnostics
title: Diagnostics: traces, self-tests and problem reports
short: Diagnostics
summary: How OSYR helps when something is wrong: the trace every tool leaves, osyr sys and its hardware test, the slow-laptop diagnosis, osyr-hwtest, and the problem report and its receiver.
order: 190
kind: piece
status: stub
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/trace.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-trace
  - board/osyr/rootfs-overlay/usr/bin/osyr-diag
  - board/osyr/rootfs-overlay/usr/bin/osyr-hwtest
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sys.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slow.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/thermal.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/power.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clock.py
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-power.service
  - board/osyr/rootfs-overlay/etc/osyr/power.conf
  - board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-power.rules
  - board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/
  - board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-resumed
  - board/osyr/rootfs-overlay/etc/osyr/diag.conf
  - scripts/diag-server.py
  - scripts/osyr-diag-receiver.service
  - board/osyr/rootfs-overlay/etc/modprobe.d/rtl8723be.conf
commands: [sys]
commit: 1bdfbf54
---

:::note
This chapter is not written yet. Its scope is the list of files above and its entry in
codeguide/README.md.
:::
