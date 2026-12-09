#!/bin/sh
# OSYR — the published image manifest, good for 90 more days.
#
#   scripts/renew-manifest.sh
#
# The signed manifest carries the date it is good until (EXPIRES): a laptop refuses it after
# that, so that a server cannot go on showing an old signed version for ever. Publishing a
# version writes a new date. With no new version in 90 days, run this before the date runs
# out: nothing else in the manifest changes.
#
# Since v0.41.0 the release key is not on this server. The first run writes the renewed
# manifest, unsigned, in build/renew/ and prints what the owner runs on his computer
# (scripts/sign-release.sh renew SHA256: it signs it and sends the signature back here). The
# same command again, once the signature is here, checks it and publishes. Needs sudo.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RELEASES="${OSYR_RELEASES:-/var/www/ccmai.org/osyr/releases}"
URL="${OSYR_RELEASES_URL:-https://ccmai.org/osyr/releases}"
SIGNERS="$ROOT/board/osyr/rootfs-overlay/etc/osyr/update-signers"
REVOKED="$ROOT/board/osyr/rootfs-overlay/etc/osyr/update-revoked"
work="$ROOT/build/renew"
m="$work/osyr.img.xz.manifest"
mkdir -p "$work"
published=$(mktemp)
trap 'rm -f "$published"' EXIT
sudo cat "$RELEASES/osyr.img.xz.manifest" > "$published"

# The renewed one is written again unless it is still the published one with a new date only
same_but_date() {
    [ -f "$m" ] && [ "$(grep -v '^EXPIRES=' "$m")" = "$(grep -v '^EXPIRES=' "$published")" ]
}
if ! same_but_date; then
    rm -f "$m" "$m.sig"
    cp "$published" "$m"
    python3 "$ROOT/scripts/image-manifest.py" --renew "$m" - >/dev/null
fi
if [ ! -f "$m.sig" ]; then
    cat <<EOT
WAITING FOR THE SIGNATURE: nothing is published yet ($(grep '^EXPIRES=' "$m")).
On the owner's computer (where the key osyr-release-2026 is):

    curl -fsSLo sign-release.sh https://raw.githubusercontent.com/ccarrillomanzanares/osyr/main/scripts/sign-release.sh
    sh sign-release.sh renew $(sha256sum "$m" | cut -d' ' -f1)

Then here, the same command again: $0
EOT
    exit 0
fi
who=$(ssh-keygen -Y find-principals -f "$SIGNERS" -s "$m.sig" 2>/dev/null | head -1)
[ -n "$who" ] && ssh-keygen -Y verify -f "$SIGNERS" -r "$REVOKED" -I "$who" -n osyr-image \
    -s "$m.sig" < "$m" >/dev/null 2>&1 || \
    { echo "The renewed manifest's signature is not good: nothing is published" >&2; exit 1; }
# the signature first under another name, then both moved: a reader sees a pair that matches
# for all but an instant, and a mismatch only means "try again"
for f in manifest.sig manifest; do
    sudo install -m 0644 "$work/osyr.img.xz.$f" "$RELEASES/.osyr.img.xz.$f.new"
done
sudo mv "$RELEASES/.osyr.img.xz.manifest.sig.new" "$RELEASES/osyr.img.xz.manifest.sig"
sudo mv "$RELEASES/.osyr.img.xz.manifest.new" "$RELEASES/osyr.img.xz.manifest"
curl -fsS "$URL/osyr.img.xz.manifest" | cmp -s - "$m" || { echo "ERROR: the website serves a different manifest" >&2; exit 1; }
rm -f "$m" "$m.sig"
echo "RENEWED $URL/osyr.img.xz.manifest (signed by $who)"
