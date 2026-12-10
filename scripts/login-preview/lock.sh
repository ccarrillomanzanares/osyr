#!/bin/sh
# inside the container: the lock picture (osyr/lockscreen.py, as osyr-lockimage draws it) as the user osyr, with
# swaylock's ring drawn where swaylock draws it (the middle; radius and colours from the look's swaylock file):
# a locked screen cannot be captured (ext-session-lock), so the ring is added here for the preview only
set -e
adduser -D osyr >/dev/null 2>&1 || true
mkdir -p /home/osyr/.config/osyr && printf 'THEME=%s\nACCENT=%s\n' "$THEME" "$ACCENT" > /home/osyr/.config/osyr/theme.conf
chown -R osyr /home/osyr
su osyr -s /bin/sh -c "OSYR_CHANGES=/ov/usr/share/osyr/changes.md OSYR_BUILD_INFO=/nonexistent \
  OSYR_LOCK_UI_FONT=/usr/share/fonts/inter/InterVariable.ttf OSYR_LOCK_FONT=/usr/share/fonts/dejavu/DejaVuSansMono.ttf \
  python3 -I -c '
import sys; sys.path.insert(0, \"/ov/usr/lib/osyr\")
from osyr import lockscreen
lockscreen.render(\"/tmp/lock.png\", now=1796916600, lang=\"$LANGUAGE\", size=(1280, 720, 1.0), network=\"\")
'"
python3 -I - "$THEME" <<'PY'
import sys
from PIL import Image, ImageDraw
conf = {"light": "/ov/etc/osyr/theme/swaylock-light.conf", "contrast": "/ov/etc/osyr/theme/swaylock-contrast.conf",
        "classic": "/ov/etc/osyr/theme/swaylock-classic.conf"}.get(sys.argv[1], "/ov/etc/swaylock/config")
kv = dict(l.split("=", 1) for l in open(conf).read().splitlines() if "=" in l and not l.startswith("#"))
r, t = int(kv["indicator-radius"]), int(kv["indicator-thickness"])
img = Image.open("/tmp/lock.png").convert("RGB")
d = ImageDraw.Draw(img)
cx, cy = img.size[0] / 2, img.size[1] / 2
d.ellipse([cx - r - t, cy - r - t, cx + r + t, cy + r + t], fill="#" + kv["ring-color"])
d.ellipse([cx - r, cy - r, cx + r, cy + r], fill="#" + kv["inside-color"])
img.save("/out.png")
PY
