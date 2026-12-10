#!/bin/sh
# inside the container: one look in /look, the repo's files in /ov
set -e
rm -f /usr/share/fonts/inter/Inter.ttc
cp /ov/etc/fonts/local.conf /etc/fonts/local.conf
fc-cache -f >/dev/null 2>&1
export XDG_RUNTIME_DIR=/tmp/run; mkdir -p $XDG_RUNTIME_DIR; chmod 700 $XDG_RUNTIME_DIR
export WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1
printf '#!/bin/sh\ncat /look/status\nexec sleep 1000\n' > /tmp/status.sh; chmod +x /tmp/status.sh
cat > /tmp/sway.conf <<EOC
output HEADLESS-1 mode 1280x800 position 0 0
include /ov/etc/osyr/theme/sway.conf
include /look/user/*
bar osyr status_command /tmp/status.sh
focus_follows_mouse no
EOC
eval "$(dbus-launch --sh-syntax)"
sway -c /tmp/sway.conf >/tmp/sway.log 2>&1 &
sleep 3
export SWAYSOCK=$(ls $XDG_RUNTIME_DIR/sway-ipc.*.sock) WAYLAND_DISPLAY=wayland-1
cat > /tmp/term.sh <<'EOT'
#!/bin/sh
# foot with the look's -o options, one per line (as osyr-term passes them: whole arguments)
n=$#
while IFS= read -r a; do [ -n "$a" ] && set -- "$@" "$a"; done < /look/foot-args
i=0; while [ $i -lt $n ]; do a=$1; shift; set -- "$@" "$a"; i=$((i+1)); done
exec foot -c /ov/etc/xdg/foot/foot.ini "$@"
EOT
chmod +x /tmp/term.sh
FOOT=/tmp/term.sh
swaymsg "exec $FOOT --title OSYR sh /chat.sh" >/dev/null
sleep 1.5
swaymsg "exec STYLE=$(cat /look/style) $FOOT --app-id falken-view --title Notes python3 /view.py" >/dev/null
sleep 1.5
swaymsg '[title="OSYR"] focus' >/dev/null
swaymsg 'resize set width 58 ppt' >/dev/null
mako -c /ov/etc/xdg/mako/config >/dev/null 2>&1 &
sleep 1
for m in $(cat /look/mode); do makoctl mode -a $m >/dev/null; done
notify-send "Reminder · 12:00" "Call the dentist"
sleep 2
sleep 3; grim /out.png; grep -i "status\|swaybar\|bar" /tmp/sway.log | tail -5 >&2
