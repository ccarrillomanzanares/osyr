#!/bin/sh
# OSYR — removes what a publication leaves behind in build/, so the disk does not fill up with each release
# (the owner's standing permission of 17 Dec 2026 covers exactly this: leftovers of publications).
#
#   scripts/publish-prune.sh [-n]          after "img", "vbox" and "hyperv" of a release are published
#   scripts/publish-prune.sh [-n] tested   after the night test of the published image has PASSED
#
# What it removes (-n only says it):
#   - build/osyr-COMMIT.img.xz, -update.img.xz, .ova, .vhdx.zip (and the .ok marks and the vbox-/hyperv- work
#     folders) of the published commit, each only if it is byte for byte what the website serves (same sha256);
#     and those of older commits (ancestors of the published one). A newer build that waits for its signature,
#     or a file not published yet, is never touched. Manifests and signatures stay (they are small).
#   - build/prev-COMMIT-*: the copies of what was on the website before. Only the latest generation stays, to go
#     back to; "tested" removes that one too (the caller has read that the night test of the published image
#     passed: this script checks only that the tested commit is the published one).
# It never touches build/output (the build itself), the website or anything outside build/.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RELEASES="${OSYR_RELEASES:-/var/www/ccmai.org/osyr/releases}"
B="$ROOT/build"
DRY=0; TESTED=0
for a in "$@"; do
    case "$a" in
        -n) DRY=1 ;;
        tested) TESTED=1 ;;
        *) echo "usage: $0 [-n] [tested]" >&2; exit 2 ;;
    esac
done

PUB=$(sudo sed -n 's/^COMMIT=//p' "$RELEASES/osyr.img.xz.info" 2>/dev/null || true)
case "$PUB" in
    [0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]*) ;;
    *) echo "No published image found in $RELEASES: nothing removed" >&2; exit 1 ;;
esac
P7=$(printf %s "$PUB" | cut -c1-7)
freed=0

drop() {  # drop PATH...: removes files or folders inside build/ only
    for p in "$@"; do
        [ -e "$p" ] || continue
        case "$p" in "$B"/*) ;; *) echo "refusing $p: not in build/" >&2; exit 1 ;; esac
        kb=$(du -sk "$p" | cut -f1)
        freed=$((freed + kb))
        if [ $DRY = 1 ]; then echo "would remove $p ($((kb / 1024)) MB)"; else rm -rf -- "$p"; echo "removed $p ($((kb / 1024)) MB)"; fi
    done
}

# local file suffix -> its name on the website
for pair in ".img.xz:osyr.img.xz" "-update.img.xz:osyr-update.img.xz" ".ova:osyr.ova" ".vhdx.zip:osyr.vhdx.zip"; do
    suffix=${pair%%:*}; name=${pair#*:}
    for f in "$B"/osyr-*"$suffix"; do
        [ -f "$f" ] || continue
        c=$(basename "$f"); c=${c#osyr-}; c=${c%"$suffix"}
        # (osyr-COMMIT.img.xz must not be taken for osyr-COMMIT-update.img.xz and the other way round)
        case "$c" in *[!0-9a-f]*|"") continue ;; esac
        if [ "$c" = "$P7" ]; then
            want=$(sudo cut -d' ' -f1 "$RELEASES/$name.sha256" 2>/dev/null || true)
            pubc=$(sudo sed -n 's/^COMMIT=//p' "$RELEASES/$name.info" 2>/dev/null | cut -c1-7)
            [ "$pubc" = "$P7" ] && [ -n "$want" ] && [ "$(sha256sum "$f" | cut -d' ' -f1)" = "$want" ] || {
                echo "kept $f: not (yet) what the website serves"; continue; }
        else
            git -C "$ROOT" merge-base --is-ancestor "$c" "$PUB" 2>/dev/null || {
                echo "kept $f: its commit is not older than the published one"; continue; }
        fi
        drop "$f" "$f.ok"
        case "$suffix" in
            .ova) drop "$B/vbox-$c" ;;
            .vhdx.zip) drop "$B/hyperv-$c" ;;
        esac
    done
done

# the copies of what was published before: one generation stays (none after "tested")
newest=""
if [ $TESTED = 1 ]; then
    tested=$(cat "$HOME/lambda-run/last-tested-commit" 2>/dev/null || true)
    [ "$tested" = "$PUB" ] || { echo "The night test ran on ${tested:-nothing}, not on the published $P7: the previous copies stay" >&2; TESTED=0; }
fi
if [ $TESTED = 0 ]; then
    f=$(ls -t "$B"/prev-*-osyr* 2>/dev/null | head -1 || true)
    [ -n "$f" ] && { newest=$(basename "$f"); newest=${newest#prev-}; newest=${newest%%-*}; }
fi
for f in "$B"/prev-*-osyr*; do
    [ -f "$f" ] || continue
    c=$(basename "$f"); c=${c#prev-}; c=${c%%-*}
    [ -n "$newest" ] && [ "$c" = "$newest" ] && continue
    drop "$f"
done

echo "$([ $DRY = 1 ] && echo 'would free' || echo freed) $((freed / 1024)) MB; published image: $P7"
df -h "$B" | tail -1
