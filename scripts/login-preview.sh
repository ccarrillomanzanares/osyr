#!/bin/sh
# OSYR — PNG previews of the graphical login screen (docs/look/login-*.png) and of the lock screen laid out the
# same way (docs/look/lock-*.png; docs/LOOK-PLAN.md): the real
# /usr/lib/osyr/osyr-greeter (--preview: no greetd, a few asterisks typed) in foot inside cage, headless, in an Alpine
# container. Needs Docker (sudo). Not part of the image or the tests.   scripts/login-preview.sh [OUT, default docs/look]
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HERE="$ROOT/scripts/login-preview"
OUTDIR="${1:-$ROOT/docs/look}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
OV="$ROOT/board/osyr/rootfs-overlay"
sudo docker build -q -t osyr-login-preview "$HERE" >/dev/null
# name theme accent language typed message
while read -r name theme accent lang typed msg; do
    sudo docker run --rm -v "$OV:/ov:ro" -v "$HERE/run.sh:/run.sh:ro" -v "$WORK:/outdir" \
        -e THEME="$theme" -e ACCENT="$accent" -e LANGUAGE="$lang" -e OSYR_GREETER_PREVIEW_TYPED="$typed" \
        -e OSYR_GREETER_PREVIEW_MESSAGE="$msg" osyr-login-preview \
        sh -c "sh /run.sh >/dev/null 2>&1; cp /out.png /outdir/login-$name.png"
done <<LIST
dark dark blue en 6 -
light light blue es 6 -
contrast contrast blue en 6 -
classic classic blue en 6 -
dark-orange dark orange fr 8 wrong
light-teal light teal de 0 -
LIST
# the lock screen, laid out as the login screen (osyr/lockscreen.py), with swaylock's ring added for the preview
while read -r name theme accent lang; do
    sudo docker run --rm -v "$OV:/ov:ro" -v "$HERE/lock.sh:/lock.sh:ro" -v "$WORK:/outdir" \
        -e THEME="$theme" -e ACCENT="$accent" -e LANGUAGE="$lang" osyr-login-preview \
        sh -c "sh /lock.sh >/dev/null 2>&1; cp /out.png /outdir/lock-$name.png"
done <<LIST
dark dark blue es
light light blue en
LIST
sudo chown -R "$(id -u):$(id -g)" "$WORK"
mkdir -p "$OUTDIR"
cp "$WORK"/login-*.png "$WORK"/lock-*.png "$OUTDIR/"
echo "previews in $OUTDIR"
