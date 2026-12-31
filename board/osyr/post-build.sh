#!/bin/sh
# OSYR — post-build: runs on $TARGET_DIR before the images are generated.
set -e
BOARD_DIR="$(dirname "$(readlink -f "$0")")"
ROOT_DIR="$(readlink -f "$BOARD_DIR/../..")"

# --- Overlay scripts: LF first, THEN the executable bit ---------------------
# (lesson learned: edited from Windows they arrive with CRLF and the shebang
#  fails; and "tr > f.lf && mv" creates a new 0644 file, so chmod goes last)
for f in "$TARGET_DIR"/usr/bin/osyr "$TARGET_DIR"/usr/bin/osyr-* \
         "$TARGET_DIR"/usr/lib/osyr/osyr/*.py "$TARGET_DIR"/usr/lib/osyr/osyr/agent/*.py \
         "$TARGET_DIR"/usr/share/osyr/skel/.bash_profile; do
    [ -f "$f" ] || continue
    # Text only: an ELF program (osyr-call-rtc, from its package) has 0x0d bytes that are not line ends,
    # and removing them broke it ("Exec format error" in v0.54.0 and v0.55.0)
    [ "$(head -c 4 "$f" | od -An -tx1 | tr -d ' \n')" = "7f454c46" ] && continue
    tr -d '\r' < "$f" > "$f.lf" && mv -f "$f.lf" "$f"
done
# --- end of the LF pass
chmod 0755 "$TARGET_DIR"/usr/bin/osyr "$TARGET_DIR"/usr/bin/osyr-* "$TARGET_DIR"/usr/lib/osyr/osyr-* "$TARGET_DIR"/usr/lib/osyr/no-editor
# Files of the retired browser updater (gone in v0.77.0, the browser now comes built in the image): a build folder
# kept from an earlier version still holds them, since the overlay is copied over it without deleting.
rm -rf "$TARGET_DIR/etc/systemd/system/osyr-firefox-update.timer" \
       "$TARGET_DIR/etc/systemd/system/osyr-firefox-update@.service" \
       "$TARGET_DIR/etc/systemd/system/timers.target.wants/osyr-firefox-update.timer" \
       "$TARGET_DIR/etc/tmpfiles.d/osyr-firefox.conf" "$TARGET_DIR/etc/sudoers.d/zz-osyr-firefox" \
       "$TARGET_DIR/usr/lib/osyr/osyr-firefox-update" "$TARGET_DIR/usr/lib/osyr/osyr/firefox_update.py" \
       "$TARGET_DIR/etc/firefox" "$TARGET_DIR/usr/share/applications/osyr-other-browser.desktop"
# The user's shell files are shipped in skel/ (the code updater never writes in /home);
# the image starts with them in place and osyr-skel-sync keeps them up to date.
# (The two files under rootfs-overlay/home/osyr/ are frozen and must not be edited or removed:
#  systems with an updater from before skel/ would delete them from the home. Edit skel/ only.)
mkdir -p "$TARGET_DIR/home/osyr"
for f in "$TARGET_DIR"/usr/share/osyr/skel/.[!.]*; do
    [ -f "$f" ] && install -m 0644 "$f" "$TARGET_DIR/home/osyr/$(basename "$f")"
done
# /etc/skel: what every new person's home starts with (osyr-homekey create copies it into the encrypted home;
# docs/MULTIUSER-PLAN.md 2.1): the same two files, so tty1's login starts the desktop (.bash_profile runs
# osyr-session) for any person. osyr-skel-sync keeps them up to date afterwards. One source, usr/share/osyr/skel.
rm -rf "$TARGET_DIR/etc/skel"
install -d -m 0755 "$TARGET_DIR/etc/skel"
for f in "$TARGET_DIR"/usr/share/osyr/skel/.[!.]*; do
    [ -f "$f" ] && install -m 0644 "$f" "$TARGET_DIR/etc/skel/$(basename "$f")"
done
[ -f "$TARGET_DIR/etc/skel/.bash_profile" ] || { echo "post-build: ERROR: no /etc/skel/.bash_profile" >&2; exit 1; }
chmod 0644 "$TARGET_DIR"/usr/lib/osyr/osyr/*.py "$TARGET_DIR"/usr/lib/osyr/osyr/agent/*.py
# The release's signing script (osyr release sign): one source, scripts/sign-release.sh
install -m 0644 "$ROOT_DIR/scripts/sign-release.sh" "$TARGET_DIR/usr/lib/osyr/sign-release.sh"
# .pyc from the working tree (ignored by git): stale in the image and not part of the commit
find "$TARGET_DIR"/usr/bin "$TARGET_DIR"/usr/lib/osyr -name __pycache__ -type d -prune -exec rm -rf {} +

# --- The old browser engine is not in the image (docs/FIREFOX-MAIN-PLAN.md, stage 6) ------------------------
# cog and WPE WebKit left the configuration in v0.77.0 and Buildroot does not delete the files of a package taken out:
# an output folder built before still holds them (and, from before v0.47.0, the WebDriver, which listens on a local
# port when started). Such a folder is not cleaned up here: the image is built from a clean target.
old_engine=$(find "$TARGET_DIR/usr/bin" "$TARGET_DIR/usr/lib" \( -name cog -o -name cogctl -o -name WPEWebDriver \
    -o -name 'libcog*' -o -name 'libwpe*' -o -name 'libWPE*' -o -name 'wpe-webkit-*' \) 2>/dev/null | head -5 | tr '\n' ' ')
if [ -n "$old_engine" ]; then
    echo "post-build: ERROR: the old browser engine is still in the target: $old_engine(an output folder built before" \
         "v0.77.0: 'make clean', then 'make'; README.md, build notes)" >&2; exit 1
fi

# --- llama.cpp: CPU backends in a single place ------------------------------
# With GGML_BACKEND_DL the variants (libggml-cpu-haswell.so, -skylakex...) are
# installed next to the binaries; llama-server looks for them in /usr/lib/ggml.
mkdir -p "$TARGET_DIR/usr/lib/ggml"
find "$TARGET_DIR/usr" -path "$TARGET_DIR/usr/lib/ggml" -prune -o \
     -name 'libggml-cpu*.so' -print | while read -r so; do
    mv -f "$so" "$TARGET_DIR/usr/lib/ggml/"
done
n=$(find "$TARGET_DIR/usr/lib/ggml" -name 'libggml-cpu*.so' | wc -l)
echo "post-build: $n ggml CPU variants in /usr/lib/ggml"
[ "$n" -gt 0 ] || echo "post-build: WARNING: no CPU variants; check external.mk"

# --- Local model (milestone 0: inside the root) -----------------------------
# 'make model' leaves them in models/. The image ships ONE model: the one etc/osyr/llama.conf names
# (MODEL= and MMPROJ=), so the commit says which model an image has. The fine-tuned model is not
# downloaded by 'make model' (it comes from the training runs): without it, whatever is in models/
# is copied, with a warning, and osyr-llama autodetects it.
mkdir -p "$TARGET_DIR/usr/share/osyr/models"
# what an earlier build left: a model that is no longer the image's must not stay
find "$TARGET_DIR/usr/share/osyr/models" -maxdepth 1 -name '*.gguf' -delete
conf_model=$(sed -n 's/^MODEL=//p' "$TARGET_DIR/etc/osyr/llama.conf" | head -n1)
conf_mmproj=$(sed -n 's/^MMPROJ=//p' "$TARGET_DIR/etc/osyr/llama.conf" | head -n1)
if [ -n "$conf_model" ] && [ -f "$ROOT_DIR/models/$conf_model" ]; then
    cp -f "$ROOT_DIR/models/$conf_model" "$TARGET_DIR/usr/share/osyr/models/"
    if [ -n "$conf_mmproj" ] && [ -f "$ROOT_DIR/models/$conf_mmproj" ]; then
        cp -f "$ROOT_DIR/models/$conf_mmproj" "$TARGET_DIR/usr/share/osyr/models/"
    else
        echo "post-build: WARNING: no vision projector models/$conf_mmproj (run 'make model')"
    fi
    echo "post-build: models copied: $conf_model $conf_mmproj"
elif ls "$ROOT_DIR"/models/*.gguf >/dev/null 2>&1; then
    cp -f "$ROOT_DIR"/models/*.gguf "$TARGET_DIR/usr/share/osyr/models/"
    echo "post-build: WARNING: models/$conf_model (the model llama.conf names) is missing; copied instead: $(ls "$ROOT_DIR"/models/*.gguf | xargs -n1 basename | tr '\n' ' ')"
else
    echo "post-build: WARNING: no models in models/ (run 'make model')"
fi

# --- SQLite with full-text search (FTS5): document search needs it -----------------------------
# external.mk builds sqlite with -DSQLITE_ENABLE_FTS5, but with per-package directories a rebuilt sqlite is not
# enough: every package that depends on it keeps the old libsqlite3 in its own per-package target, and the final
# target takes the file from the last of them in alphabetical order (v0.51.0 and v0.52.0 shipped without FTS5 so).
# A library without the fts5 module stops the build here (the fix: README.md, "Build notes" in MILESTONE-0.md).
SQLITE_LIB=$(find "$TARGET_DIR/usr/lib" -maxdepth 1 -name 'libsqlite3.so.*' -type f 2>/dev/null | head -1)
if [ -z "$SQLITE_LIB" ]; then
    echo "post-build: ERROR: no libsqlite3 in the target (document search needs it)" >&2; exit 1
fi
if ! grep -qaF fts5vocab "$SQLITE_LIB"; then
    echo "post-build: ERROR: $(basename "$SQLITE_LIB") has no full-text search (FTS5): a per-package directory kept" \
         "an old sqlite. Rebuild sqlite's dependents (README.md, build notes)" >&2; exit 1
fi
echo "post-build: $(basename "$SQLITE_LIB") has FTS5"

# --- systemd with access lists (uaccess): the person on screen reaches sound, camera and GPU -------------
# Since v0.60 nobody is in the audio/video/render groups: logind gives the person of the active session on seat0 an
# access list on those devices, which needs systemd built with ACL (BR2_PACKAGE_ACL; the uaccess rule of
# 73-seat-late.rules and udev's uaccess builtin exist only then). The v0.60.0 test image of 15 Dec 2026 had systemd
# rebuilt with ACL in its own per-package folder, but the final target took 59 packages' copies of the old build
# (-ACL): PipeWire saw only its stand-in sink, no microphone, no camera.
SD_SHARED=$(find "$TARGET_DIR/usr/lib/systemd" -maxdepth 1 -name 'libsystemd-shared-*.so' -type f 2>/dev/null | head -1)
if [ -z "$SD_SHARED" ] || ! grep -qaF ' +ACL ' "$SD_SHARED"; then
    echo "post-build: ERROR: systemd in the target is built without ACL (no uaccess: no sound, camera or GPU for" \
         "the person on screen). If BR2_PACKAGE_ACL=y, a per-package folder kept an old systemd:" \
         "scripts/per-package-stale.py --fix, then make again (README.md, build notes)" >&2; exit 1
fi
if ! grep -qF 'RUN{builtin}+="uaccess"' "$TARGET_DIR/usr/lib/udev/rules.d/73-seat-late.rules" 2>/dev/null; then
    echo "post-build: ERROR: 73-seat-late.rules does not run udev's uaccess builtin (an old systemd's file):" \
         "scripts/per-package-stale.py --fix, then make again" >&2; exit 1
fi
echo "post-build: systemd has ACL and the uaccess rule"
# Any other rebuilt package that its dependents still hold old: what reached the image is not what was built
if [ -n "$BASE_DIR" ] && [ -d "$BASE_DIR/per-package" ]; then
    if ! python3 -B "$ROOT_DIR/scripts/per-package-stale.py" --out "$BASE_DIR" --quiet; then
        echo "post-build: ERROR: old copies of rebuilt packages in per-package folders (above)" >&2; exit 1
    fi
fi

# --- OSYR Browser: the pinned files, its libraries, and it all agrees (docs/FIREFOX-MAIN-PLAN.md) -----------
# The browser's folder becomes the unpacked package again: an earlier version's files stay in the target after a
# version change, and Buildroot's RPATH step (before this script) rewrites libonnxruntime.so's broken RUNPATH. Only
# our XPI is added to it. Nothing after this script touches ELF files.
if grep -q '^BR2_PACKAGE_OSYR_BROWSER=y' "$BR2_CONFIG"; then
    br_var() { sed -n "s/^$2 = //p" "$ROOT_DIR/package/$1/$1.mk"; }
    BR_PKG="$BUILD_DIR/osyr-browser-$(br_var osyr-browser OSYR_BROWSER_MOZILLA_VERSION)-$(br_var osyr-browser OSYR_BROWSER_RELEASE)/osyr-browser"
    BR_XPI="$BUILD_DIR/osyr-browser-ext-$(br_var osyr-browser-ext OSYR_BROWSER_EXT_VERSION)/falken-browser.xpi"
    if [ ! -f "$BR_PKG/application.ini" ]; then
        echo "post-build: ERROR: no unpacked OSYR Browser in $BR_PKG (make osyr-browser-dirclean, then make)" >&2; exit 1
    fi
    rsync -a --checksum --delete --chmod=u=rwX,go=rX --exclude=/browser/extensions/falken-browser@osyr.org.xpi \
        "$BR_PKG/" "$TARGET_DIR/usr/lib/osyr-browser/"
    # (left in the target by an earlier build: the link and the copy of the XPI for Mozilla's own Firefox)
    rm -rf "$TARGET_DIR/usr/bin/osyr-browser" "$TARGET_DIR/usr/share/osyr/firefox"
    BR_READELF=$(ls "$HOST_DIR"/bin/*-linux-readelf 2>/dev/null | head -1)
    if ! python3 -I -B "$ROOT_DIR/scripts/check-osyr-browser.py" "$TARGET_DIR" "${BR_READELF:-readelf}" \
            "$BR_PKG" "$BR_XPI"; then
        echo "post-build: ERROR: OSYR Browser is not complete (above)" >&2; exit 1
    fi
fi

# --- /home holds only osyr -----------------------------------------------------------------------------------
# On 19 Dec 2026 a test harness wrote a stray folder (the build user's name) under the target's /home and it went into
# an image. The only account home the image ships is /home/osyr; anything else there is a leftover: stop the build.
if [ -d "$TARGET_DIR/home" ]; then
    stray=$(find "$TARGET_DIR/home" -mindepth 1 -maxdepth 1 ! -name osyr 2>/dev/null | head -5 | tr '\n' ' ')
    if [ -n "$stray" ]; then
        echo "post-build: ERROR: unexpected entries in the target's /home (only osyr belongs there): $stray" \
             "(a test harness leftover? remove them from the target, then make again)" >&2; exit 1
    fi
fi
echo "post-build: /home holds only osyr"

# The same kind of leftover elsewhere (the image of 20 Dec 2026 shipped an empty /h and /run/user/1000): the top
# folder holds only what Buildroot and this tree put there, and nobody's session folder is shipped.
for e in "$TARGET_DIR"/* "$TARGET_DIR"/.[!.]*; do
    [ -e "$e" ] || [ -L "$e" ] || continue
    case "$(basename "$e")" in
        THIS_IS_NOT_YOUR_ROOT_FILESYSTEM|bin|boot|dev|etc|home|lib|lib64|linuxrc|media|mnt|opt|proc|root|run|sbin|srv|sys|tmp|usr|var) ;;
        *) echo "post-build: ERROR: unexpected entry at the top of the target: /$(basename "$e")" \
                "(a test harness leftover? remove it from the target, then make again)" >&2; exit 1 ;;
    esac
done
if [ -d "$TARGET_DIR/run/user" ]; then
    echo "post-build: ERROR: the target holds /run/user (a session folder is never shipped; remove it, then make again)" >&2
    exit 1
fi
echo "post-build: the top folder and /run hold no leftovers"

# --- Fonts: their folders dated by this build -------------------------------------------------------------
# fontconfig keeps a user's cache (~/.cache/fontconfig) while the font folders keep their date, and the per-package
# build's rsync keeps the date of the first build: after an update a new font (Inter, v0.52.0) went unseen. Every
# build dates the folders anew, so fontconfig reads them again (osyr-skel-sync also runs fc-cache once per image).
if [ -d "$TARGET_DIR/usr/share/fonts" ]; then
    find "$TARGET_DIR/usr/share/fonts" -type d -exec touch {} +
    echo "post-build: font folders dated $(date -u +%Y-%m-%dT%H:%M:%SZ)"
fi

# --- OSYR version of this image -------------------------------------------------------------------
# The newest entry of the changelog (the list scripts/changes-md.py writes into the image as changes.md). If HEAD
# carries a v* tag it must be the same: one source of truth, and a build that disagrees stops here.
OSYR_VERSION=$(sed -n 's/^<h2>v\([0-9][0-9.]*\) .*/\1/p' "$ROOT_DIR/web/changelog.html" 2>/dev/null | head -1)
[ -n "$OSYR_VERSION" ] || { echo "post-build: ERROR: no version entry in web/changelog.html" >&2; exit 1; }
HEAD_TAG=$(git -C "$ROOT_DIR" tag --points-at HEAD -l 'v*' --sort=-v:refname 2>/dev/null | head -1)
if [ -n "$HEAD_TAG" ] && [ "$HEAD_TAG" != "v$OSYR_VERSION" ]; then
    echo "post-build: ERROR: HEAD is tagged $HEAD_TAG but the newest changelog entry is v$OSYR_VERSION" >&2; exit 1
fi

# --- Code version the image is built from ----------------------------------
# 'osyr update code' starts from this commit to know what has changed.
{
    echo "COMMIT=$(git -C "$ROOT_DIR" rev-parse HEAD 2>/dev/null || echo unknown)"
    # new files without 'git add' too: Buildroot copies them anyway
    [ -z "$(git -C "$ROOT_DIR" status --porcelain --untracked-files=all 2>/dev/null)" ] && \
        git -C "$ROOT_DIR" rev-parse HEAD >/dev/null 2>&1 && echo "DIRTY=no" || echo "DIRTY=yes"
    echo "DATE=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "VERSION=$OSYR_VERSION"
} > "$TARGET_DIR/etc/osyr/build-info"
echo "post-build: build-info $(head -1 "$TARGET_DIR/etc/osyr/build-info") version $OSYR_VERSION"

# --- OSYR's own version in /etc/os-release (Buildroot's stays as BUILDROOT_VERSION) ---------------
# A code update writes the same lines again (osyr/version.py sync).
OSREL="$TARGET_DIR/usr/lib/os-release"
[ -f "$OSREL" ] || OSREL="$TARGET_DIR/etc/os-release"
if [ -f "$OSREL" ]; then
    br=$(sed -n 's/^VERSION_ID=//p' "$OSREL" | tr -d '"' | head -1)
    sed -i -e '/^\(NAME\|VERSION\|VERSION_ID\|PRETTY_NAME\|BUILDROOT_VERSION\)=/d' "$OSREL"
    {
        echo "NAME=OSYR"
        echo "VERSION=\"$OSYR_VERSION\""
        echo "VERSION_ID=$OSYR_VERSION"
        echo "PRETTY_NAME=\"OSYR $OSYR_VERSION\""
        echo "BUILDROOT_VERSION=$br"
    } >> "$OSREL"
    echo "post-build: os-release says OSYR $OSYR_VERSION (Buildroot $br)"
else
    echo "post-build: ERROR: no os-release in the target" >&2; exit 1
fi

# --- osyr-diag: receiver token ----------------------------------------------
# The token is not in git: it is read from local/diag.token if present. Owner
# and mode (root:osyr 0640) are set by permissions.txt; that is why the file
# always exists (empty if there is no token: osyr-diag treats it as "no upload").
if [ -f "$ROOT_DIR/local/diag.token" ]; then
    install -m 0640 "$ROOT_DIR/local/diag.token" "$TARGET_DIR/etc/osyr/diag.token"
    echo "post-build: osyr-diag token installed"
else
    : > "$TARGET_DIR/etc/osyr/diag.token"
    chmod 0640 "$TARGET_DIR/etc/osyr/diag.token"
    echo "post-build: WARNING: no local/diag.token, osyr-diag will not be able to upload"
fi

# --- Models outside the agent's folder ------------------------------------------
# Document search's embedding model (osyr files search; docs/DOCSEARCH-PLAN.md): in its own folder, so that
# osyr-llama never takes it for the agent's model
mkdir -p "$TARGET_DIR/usr/share/osyr/models/embed"
if ls "$ROOT_DIR"/models/embed/*.gguf >/dev/null 2>&1; then
    cp -f "$ROOT_DIR"/models/embed/*.gguf "$TARGET_DIR/usr/share/osyr/models/embed/"
    echo "post-build: embedding model: $(ls "$ROOT_DIR"/models/embed/*.gguf | xargs -n1 basename)"
else
    echo "post-build: WARNING: no embedding model in models/embed (run 'make model'): search by words only"
fi
# whisper (until v0.63.0): an output built before keeps its files in target/ (Buildroot never removes a package
# taken out of the configuration), so they go here
rm -rf "$TARGET_DIR/usr/share/osyr/models/whisper" "$TARGET_DIR/opt/whisper"

# Speech recognition (Cohere Transcribe 2.0 Nano, run by /opt/asr/bin/asr-server): the decoder and its audio
# encoder (mmproj-*), in their own folder so that osyr-llama never takes them for the agent's model
# An image without them cannot listen at all: the build fails unless both files are there with the hashes
# scripts/download-model.sh pins (OSYR_NO_STT=1 builds a development image without them, with a warning).
rm -rf "$TARGET_DIR/usr/share/osyr/models/stt"
mkdir -p "$TARGET_DIR/usr/share/osyr/models/stt"
stt_bad=""
stt_pins=$(sed -n 's|^get "[^"]*" "stt/\([^"]*\)" \([0-9a-f]\{64\}\)$|\1 \2|p' "$ROOT_DIR/scripts/download-model.sh")
[ -n "$stt_pins" ] || stt_bad="no stt pins found in scripts/download-model.sh"
while read -r name sum; do
    [ -n "$name" ] || continue
    f="$ROOT_DIR/models/stt/$name"
    if [ ! -f "$f" ]; then
        stt_bad="$stt_bad models/stt/$name missing;"
    elif [ "$(sha256sum "$f" | cut -d' ' -f1)" != "$sum" ]; then
        stt_bad="$stt_bad models/stt/$name has the wrong sha256;"
    else
        cp -f "$f" "$TARGET_DIR/usr/share/osyr/models/stt/"
    fi
done <<EOF
$stt_pins
EOF
if [ -z "$stt_bad" ]; then
    echo "post-build: speech model: $(ls "$TARGET_DIR"/usr/share/osyr/models/stt | tr '\n' ' ')"
elif [ "${OSYR_NO_STT:-}" = 1 ]; then
    echo "post-build: WARNING: speech model not in the image (OSYR_NO_STT=1):$stt_bad"
else
    echo "post-build: ERROR: speech model:$stt_bad run 'make model' (or OSYR_NO_STT=1 for a development image)" >&2
    exit 1
fi

# --- Voices for reading aloud (Piper, with sherpa-onnx) ------------------------
# 'make model' leaves them in models/piper/<language>/ (model.onnx, tokens.txt, sid) and
# models/piper/espeak-ng-data (one copy for all). Without them, voice.py uses espeak.
rm -rf "$TARGET_DIR/usr/share/osyr/models/piper"
if [ -d "$ROOT_DIR/models/piper/espeak-ng-data" ]; then
    mkdir -p "$TARGET_DIR/usr/share/osyr/models/piper"
    cp -a "$ROOT_DIR/models/piper/espeak-ng-data" "$TARGET_DIR/usr/share/osyr/models/piper/"
    for d in "$ROOT_DIR"/models/piper/*/; do
        [ -f "$d/model.onnx" ] || continue
        l=$(basename "$d")
        mkdir -p "$TARGET_DIR/usr/share/osyr/models/piper/$l"
        cp -f "$d/model.onnx" "$d/tokens.txt" "$d/sid" "$d/voice" "$d/MODEL_CARD" "$TARGET_DIR/usr/share/osyr/models/piper/$l/"
    done
    echo "post-build: voices: $(cat "$ROOT_DIR"/models/piper/*/voice 2>/dev/null | tr '\n' ' ')"
else
    echo "post-build: WARNING: no voices in models/piper (run 'make model'): espeak will be used"
fi

# --- Sound: PipeWire for every application ------------------------------------
# User services (started by systemd --user when osyr logs in): PipeWire,
# its PulseAudio server (pipewire-pulse) and WirePlumber.
USER_UNITS="$TARGET_DIR/etc/systemd/user"
mkdir -p "$USER_UNITS/sockets.target.wants" "$USER_UNITS/default.target.wants" \
         "$USER_UNITS/pipewire.service.wants"
for u in pipewire.socket pipewire-pulse.socket; do
    [ -f "$TARGET_DIR/usr/lib/systemd/user/$u" ] && \
        ln -sf "/usr/lib/systemd/user/$u" "$USER_UNITS/sockets.target.wants/$u"
done
for u in pipewire.service pipewire-pulse.service; do
    [ -f "$TARGET_DIR/usr/lib/systemd/user/$u" ] && \
        ln -sf "/usr/lib/systemd/user/$u" "$USER_UNITS/default.target.wants/$u"
done
# Document index (osyr files index): every 15 minutes, only while plugged in and not busy
mkdir -p "$USER_UNITS/timers.target.wants"
ln -sf /usr/lib/systemd/user/osyr-docsearch.timer "$USER_UNITS/timers.target.wants/osyr-docsearch.timer"
# Calls (osyr call): started at login, and only when the person has an account (its condition)
ln -sf /usr/lib/systemd/user/osyr-call.service "$USER_UNITS/default.target.wants/osyr-call.service"
if [ -f "$TARGET_DIR/usr/lib/systemd/user/wireplumber.service" ]; then
    ln -sf /usr/lib/systemd/user/wireplumber.service "$USER_UNITS/pipewire.service.wants/wireplumber.service"
    ln -sf /usr/lib/systemd/user/wireplumber.service "$USER_UNITS/pipewire-session-manager.service"
fi
# The pulseaudio package only provides libpulse (loaded by Firefox, SDL...): its
# daemon must never start, the PulseAudio server is pipewire-pulse.
for u in pulseaudio.service pulseaudio.socket; do
    ln -sf /dev/null "$USER_UNITS/$u"
done
if [ -f "$TARGET_DIR/etc/pulse/client.conf" ]; then
    sed -i -E 's/^;? *autospawn *=.*/autospawn = no/' "$TARGET_DIR/etc/pulse/client.conf"
    grep -q '^autospawn = no' "$TARGET_DIR/etc/pulse/client.conf" || \
        echo 'autospawn = no' >> "$TARGET_DIR/etc/pulse/client.conf"
fi
# ALSA: the "default" device is PipeWire (aplay, SDL games, etc.)
mkdir -p "$TARGET_DIR/etc/alsa/conf.d"
for f in 50-pipewire.conf 99-pipewire-default.conf; do
    for d in usr/share/alsa/alsa.conf.d usr/share/pipewire/alsa-conf; do
        if [ -f "$TARGET_DIR/$d/$f" ]; then
            ln -sf "/$d/$f" "$TARGET_DIR/etc/alsa/conf.d/$f"
            break
        fi
    done
done
echo "post-build: sound: $(ls "$TARGET_DIR/etc/alsa/conf.d" 2>/dev/null | tr '\n' ' ')"

# --- Services -----------------------------------------------------------------
WANTS="$TARGET_DIR/etc/systemd/system/multi-user.target.wants"
mkdir -p "$WANTS"
# (the agent's model is not wanted at boot: osyr-llama-wake.socket starts it on demand, osyr-llama.service)
# No person lingers: their linger files are removed at every start, before logind (osyr/people.py)
mkdir -p "$TARGET_DIR/etc/systemd/system/sysinit.target.wants"
ln -sf /etc/systemd/system/osyr-linger-clear.service \
    "$TARGET_DIR/etc/systemd/system/sysinit.target.wants/osyr-linger-clear.service"
# cron: BusyBox has crond and crontab; OSYR gives them a service and a folder (30 Nov)
ln -sf /etc/systemd/system/crond.service "$WANTS/crond.service"
ln -sf /etc/systemd/system/crond.service "$TARGET_DIR/etc/systemd/system/cron.service"
for unit in iwd.service systemd-networkd.service systemd-resolved.service bluetooth.service; do
    for d in usr/lib/systemd/system lib/systemd/system; do
        if [ -f "$TARGET_DIR/$d/$unit" ]; then
            ln -sf "/$d/$unit" "$WANTS/$unit"
            break
        fi
    done
done
# CUPS ships an LPD listener (port 515, cups-lpd.socket) that systemd's presets enable: OSYR never
# serves printers to others, so it is masked (the v0.47.0 boot test found it open, 9 Dec 2026)
ln -sf /dev/null "$TARGET_DIR/etc/systemd/system/cups-lpd.socket"
ln -sf /dev/null "$TARGET_DIR/etc/systemd/system/cups-lpd@.service"
# resolv.conf managed by systemd-resolved
ln -sf ../run/systemd/resolve/stub-resolv.conf "$TARGET_DIR/etc/resolv.conf"

# --- Printing and scanning: mDNS leaves only from Avahi (docs/SECURITY.md 9a) -------------
# Written here and not in the overlay: it names the avahi user (made with the image's users, after
# this script, by Avahi's package), and a code update would carry an overlay file to images without
# that user, where the whole firewall would then fail to load.
if [ -x "$TARGET_DIR/usr/sbin/avahi-daemon" ]; then
    mkdir -p "$TARGET_DIR/etc/nftables.d"
    cat > "$TARGET_DIR/etc/nftables.d/50-osyr-mdns.nft" <<'NFT'
# OSYR (made by the image's build) — mDNS leaves this computer only from Avahi, which announces
# nothing: no other program can announce the computer or a service on the local network.
add rule inet osyr output udp dport 5353 meta skuid != "avahi" drop
add rule inet osyr output udp sport 5353 meta skuid != "avahi" drop
NFT
fi

# --- SSH: disabled (preset 10-osyr.preset) and, if enabled, keys only
if [ -f "$TARGET_DIR/etc/ssh/sshd_config" ]; then
    sed -i -E 's/^#?(PasswordAuthentication|KbdInteractiveAuthentication) .*/\1 no/; s/^#?PermitRootLogin .*/PermitRootLogin no/' \
        "$TARGET_DIR/etc/ssh/sshd_config"
fi

# --- sudo: the wheel group administers (with password) ----------------------
if [ -f "$TARGET_DIR/etc/sudoers.d/wheel" ]; then
    chmod 0440 "$TARGET_DIR"/etc/sudoers.d/*
    grep -qE '^[@#]includedir /etc/sudoers.d' "$TARGET_DIR/etc/sudoers" 2>/dev/null || \
        echo '@includedir /etc/sudoers.d' >> "$TARGET_DIR/etc/sudoers"
fi

# --- GRUB ----------------------------------------------------------------------
# Buildroot's generic grub.cfg in the root would confuse the embedded config's
# search for /boot/grub/grub.cfg (lesson learned).
rm -f "$TARGET_DIR/boot/grub/grub.cfg"

# --- The kernel's options, for an update or rollback to check (osyr/image.py KERNEL_CONFIGS): a system whose kernel
# lacks fscrypt cannot open the people's encrypted homes, so it is refused as a way to go (docs/MULTIUSER-PLAN.md 2.3.5)
KCONF="$(ls -d "$BUILD_DIR"/linux-[0-9]*/ 2>/dev/null | head -1).config"
if [ -f "$KCONF" ]; then
    mkdir -p "$TARGET_DIR/usr/share/osyr"
    grep '^CONFIG_' "$KCONF" > "$TARGET_DIR/usr/share/osyr/kernel.config"
    chmod 644 "$TARGET_DIR/usr/share/osyr/kernel.config"
else
    echo "post-build: no kernel .config found under $BUILD_DIR (usr/share/osyr/kernel.config not shipped)" >&2
fi

# --- GRUB for the internal disk (osyr-install) --------------------------------
# Separate cores for the disk: they look for /osyr/grub/grub.cfg instead of the
# USB's /boot/grub/grub.cfg, so with both plugged in each one boots its own
# system. They include loadenv: grubenv picks root A or B.
BOOT_OUT="$TARGET_DIR/usr/lib/osyr/boot"
GRUB_BUILD="$(ls -d "$BUILD_DIR"/grub2-*/ | grep -v host- | head -1)"
MODS="boot linux ext2 fat part_msdos part_gpt normal search search_fs_file search_fs_uuid test loadenv"
mkdir -p "$BOOT_OUT"
"$HOST_DIR/bin/grub-mkimage" -d "$GRUB_BUILD/build-i386-pc/grub-core" -O i386-pc \
    -o "$BOOT_OUT/core-pc.img" -p /osyr/grub -c "$BOARD_DIR/grub-embed-disk.cfg" $MODS biosdisk
"$HOST_DIR/bin/grub-mkimage" -d "$GRUB_BUILD/build-x86_64-efi/grub-core" -O x86_64-efi \
    -o "$BOOT_OUT/bootx64.efi" -p /osyr/grub -c "$BOARD_DIR/grub-embed-disk.cfg" $MODS efi_gop
cp -f "$GRUB_BUILD/build-i386-pc/grub-core/boot.img" "$BOOT_OUT/boot.img"
echo "post-build: disk GRUB: $(ls "$BOOT_OUT" | tr '\n' ' ')"
