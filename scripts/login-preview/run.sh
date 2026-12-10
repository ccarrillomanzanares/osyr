#!/bin/sh
# inside the container: the login screen (osyr-greeter --preview) in cage, headless, then a picture with grim
set -e
rm -f /usr/share/fonts/inter/Inter.ttc
cp /ov/etc/fonts/local.conf /etc/fonts/local.conf 2>/dev/null || true
fc-cache -f >/dev/null 2>&1
export XDG_RUNTIME_DIR=/tmp/run; mkdir -p $XDG_RUNTIME_DIR; chmod 700 $XDG_RUNTIME_DIR
export WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 WLR_HEADLESS_OUTPUTS=1
export OSYR_GREETER_READY=/tmp/ready OSYR_CHANGES=/ov/usr/share/osyr/changes.md OSYR_BUILD_INFO=/nonexistent
foot_opts=$(python3 -I -c '
import sys; sys.path.insert(0, "/ov/usr/lib/osyr")
from osyr import login
c = login.colours(sys.argv[1], sys.argv[2])
print(" ".join(["-o colors-dark.background=" + c["bg"], "-o colors-dark.foreground=" + c["fg"]]))' "$THEME" "$ACCENT")
# shellcheck disable=SC2086
cage -d -- foot -c /ov/etc/osyr/greeter/foot.ini $foot_opts python3 -I /ov/usr/lib/osyr/osyr-greeter --preview "$THEME" "$ACCENT" "$LANGUAGE" >/tmp/cage.log 2>&1 &
for i in $(seq 60); do [ -e /tmp/ready ] && break; sleep 0.5; done
sleep 2
export WAYLAND_DISPLAY=$(ls $XDG_RUNTIME_DIR | grep '^wayland-[0-9]*$' | head -1)
grim /out.png
