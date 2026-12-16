---
id: calls
title: Calls: SIP, private calls, groups and video
short: Calls
summary: SIP calls with baresip, and private end-to-end encrypted calls by link: the keys in Python, the media helper in C++, the call server, the relay and the group forwarder in Go.
order: 140
kind: piece
status: stub
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-calld
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-calld-ring
  - board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call.service
  - board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call-ring.service
  - board/osyr/rootfs-overlay/usr/share/osyr/call/
  - board/osyr/rootfs-overlay/usr/share/osyr/pipewire/call-echo-cancel.conf
  - scripts/call-server.py
  - scripts/call-page-pin.py
  - scripts/call-rtc-hostbuild.sh
  - scripts/call-view-hostbuild.sh
  - scripts/osyr-call-apache.conf
  - scripts/osyr-call.service
  - sfu/
  - package/osyr-call-rtc/
  - package/osyr-call-capture/
  - package/osyr-call-view/
  - package/libdatachannel/
  - package/baresip/
  - package/libre/
commands: [call]
commit: 1bdfbf54
---

:::note
This chapter is not written yet. Its scope is the list of files above and its entry in
codeguide/README.md.
:::
