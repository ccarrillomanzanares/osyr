#!/bin/sh
# OSYR — PNG previews of the looks from the real configuration files (docs/LOOK-PLAN.md, docs/look/): sway headless,
# foot, mako and the bar's blocks in an Alpine container (sway, foot, grim, mako, Inter, JetBrains Mono, DejaVu), one per look.
# Needs Docker (sudo). Not part of the image or the tests.   scripts/look-preview.sh [OUT, default docs/look]
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HERE="$ROOT/scripts/look-preview"
OUTDIR="${1:-$ROOT/docs/look}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
OV="$ROOT/board/osyr/rootfs-overlay"
python3 "$HERE/gen.py" "$WORK"
sudo docker build -q -t osyr-look-preview "$HERE" >/dev/null
mkdir -p "$WORK/out"
for l in dark light contrast classic light-orange dark-green; do
    sudo docker run --rm --cap-add SYS_NICE -v "$OV:/ov:ro" -v "$WORK/$l:/look:ro" \
        -v "$OV/usr/lib/falken/falken:/falken/falken:ro" -v "$HERE/chat.sh:/chat.sh:ro" -v "$HERE/view.py:/view.py:ro" \
        -v "$HERE/run.sh:/run.sh:ro" -v "$WORK/out:/outdir" osyr-look-preview \
        sh -c "sh /run.sh >/dev/null 2>&1 && cp /out.png /outdir/$l.png"
done
sudo chown -R "$(id -u):$(id -g)" "$WORK/out"
mkdir -p "$OUTDIR"
cp "$WORK"/out/*.png "$OUTDIR/"
echo "previews in $OUTDIR"
