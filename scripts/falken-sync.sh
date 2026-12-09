#!/bin/sh
# Copies the Falken library, its host's view and the Falken applications OSYR ships into the
# image's files (usr/lib/falken), from a checkout of github.com/AI-CCMAI/falken.
#
#   scripts/falken-sync.sh [path to the falken checkout, default ~/falken]
#
# Falken is developed and tested in its own repository; OSYR carries a copy so that the
# tests, the benchmark, the sandbox and the file-by-file update all use the tree as it is.
# VERSION records the commit the copy was taken from: commit both together.
set -eu
SRC="${1:-$HOME/falken}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DST="$ROOT/board/osyr/rootfs-overlay/usr/lib/falken"
[ -d "$SRC/reference/python/falken" ] || { echo "no Falken checkout in $SRC" >&2; exit 1; }
if [ -n "$(git -C "$SRC" status --porcelain)" ]; then
    echo "the Falken checkout has changes that are not committed: commit them first" >&2
    exit 1
fi
rm -rf "$DST"
mkdir -p "$DST/falken" "$DST/apps"
cp "$SRC"/reference/python/falken/*.py "$DST/falken/"
# The applications OSYR ships: one manifest and one folder each
for app in notes agenda music photos browser mail documents sheets slides diagrams news weather maps videos contacts; do
    cp "$SRC/apps/$app.json" "$DST/apps/"
    mkdir -p "$DST/apps/$app"
    cp "$SRC/apps/$app"/*.py "$DST/apps/$app/"
    # (an application's own data, such as News' catalogue of feeds)
    for f in "$SRC/apps/$app"/*.json; do
        [ -f "$f" ] && cp "$f" "$DST/apps/$app/"
    done
done
cp "$SRC/LICENSE-CODE" "$DST/LICENSE"
printf 'falken %s (%s)\nhttps://github.com/AI-CCMAI/falken\n' \
    "$(git -C "$SRC" rev-parse HEAD)" "$(git -C "$SRC" log -1 --format=%cs)" > "$DST/VERSION"
echo "Falken $(git -C "$SRC" rev-parse --short HEAD) copied to ${DST#"$ROOT"/}"
