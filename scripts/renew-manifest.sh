#!/bin/sh
# OSYR — the published image manifest, good for 90 more days.
#
#   scripts/renew-manifest.sh
#
# The signed manifest carries the date it is good until (EXPIRES): a laptop refuses it after
# that, so that a server cannot go on showing an old signed version for ever. Publishing a
# version writes a new date. With no new version in 90 days, run this before the date runs
# out: nothing else in the manifest changes. Needs the release key and sudo, as publishing.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RELEASES="${OSYR_RELEASES:-/var/www/ccmai.org/osyr/releases}"
URL="${OSYR_RELEASES_URL:-https://ccmai.org/osyr/releases}"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
m="$work/osyr.img.xz.manifest"
sudo cat "$RELEASES/osyr.img.xz.manifest" > "$m"
python3 "$ROOT/scripts/image-manifest.py" --renew "$m"
ssh-keygen -Y verify -f "$ROOT/board/osyr/rootfs-overlay/etc/osyr/update-signers" \
    -r "$ROOT/board/osyr/rootfs-overlay/etc/osyr/update-revoked" \
    -I osyr-release@ccmai.org -n osyr-image -s "$m.sig" < "$m" >/dev/null || \
    { echo "The renewed manifest does not verify: nothing is published" >&2; exit 1; }
# the signature first under another name, then both moved: a reader sees a pair that matches
# for all but an instant, and a mismatch only means "try again"
for f in manifest.sig manifest; do
    sudo install -m 0644 "$work/osyr.img.xz.$f" "$RELEASES/.osyr.img.xz.$f.new"
done
sudo mv "$RELEASES/.osyr.img.xz.manifest.sig.new" "$RELEASES/osyr.img.xz.manifest.sig"
sudo mv "$RELEASES/.osyr.img.xz.manifest.new" "$RELEASES/osyr.img.xz.manifest"
curl -fsS "$URL/osyr.img.xz.manifest" | cmp -s - "$m" || { echo "ERROR: the website serves a different manifest" >&2; exit 1; }
echo "RENEWED $URL/osyr.img.xz.manifest"
