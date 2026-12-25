#!/bin/sh
# Runs inside the container (see sandbox/session): sets up the home folder of
# a machine that has already been through its first start, and starts the chat.
set -eu
python3 /run/osyr/doubles/hw.py --sysfs /sys
# What osyr-power.service leaves at boot on a real machine: the profile of the power source
# ('osyr sys power' said "profile not applied", which no booted OSYR says; seen on a real laptop, 1 Dec)
# Written through the session's link power.json -> hw/power.json: /run/osyr itself is not writable here (sandbox/session)
python3 -c 'import json, sys; sys.path.insert(0, "/usr/lib/osyr"); from osyr import power
json.dump({"profile": "ac" if power.on_ac() else "battery"}, open(power.STATE, "w"))' || true
# Buildroot's note in the build tree's root is not on a laptop: a model that lists / saw it
# (only where the root can be written, --system; elsewhere it stays)
[ "${OSYR_SYSTEM_LOCKED:-0}" != 1 ] || rm -f /THIS_IS_NOT_YOUR_ROOT_FILESYSTEM 2>/dev/null || true
# The image makes an administrator line a control group of its own through the user's systemd; this session has none
# (tests/doubles/cgroup_hook.py): a sitecustomize in the overlay's site-packages turns that rule off for the session
if [ "${OSYR_SYSTEM_LOCKED:-0}" = 1 ]; then
    site=$(python3 -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])') &&
        cp /run/osyr/doubles/cgroup_hook.py "$site/sitecustomize.py" 2>/dev/null || true
fi
# The users and groups of the pretend system, in the files a model may read (tests/doubles/accounts.py)
# (no `|| true` on the two inits: a double that failed to start left the model a broken system that looked like its own
# failure; set -e now ends the session without a result, and the bench reports an ERROR run; 12 Dec 2026)
[ "${OSYR_SYSTEM_LOCKED:-0}" != 1 ] || python3 /run/osyr/doubles/admin.py init
# (the benchmark starts from an empty home folder and puts its own files in)
[ "${OSYR_SANDBOX_SKEL:-1}" = 0 ] || cp -r /run/osyr/skel/. "$HOME"/
mkdir -p "$HOME/.config/osyr" "$HOME/.local/state/osyr" "$HOME/.local/share/osyr"
: > "$HOME/.local/state/osyr/firstboot-done"
# A box that the scenario starts with programs in: what 'osyr box' keeps of it (tests/doubles/box.py)
python3 /run/osyr/doubles/box.py init
if [ -S /run/osyr/model.sock ]; then
    # The model is outside: a relay gives the chat a local address for it
    python3 /run/osyr/relay.py 127.0.0.1 8090 /run/osyr/model.sock &
    # With the model server itself there too (the benchmark), the chat uses that one and
    # this is its second model, the one it hands hard tasks to
    active=sandbox
    [ -S /run/osyr/llama.sock ] && active=local
    (umask 077; cat > "$HOME/.config/osyr/ai.json" <<JSON
{"active": "$active", "providers": {"sandbox": {"url": "http://127.0.0.1:8090/v1", "model": "",
 "context": ${OSYR_SANDBOX_CONTEXT:-16384}}}}
JSON
    )
fi
if [ -S /run/osyr/llama.sock ]; then
    # The benchmark: the model server itself, where the chat expects the local one (since v0.60 the chat's default is
    # the guard's socket: OSYR_LLAMA_PORT points it at this relay)
    export OSYR_LLAMA_PORT="${OSYR_LLAMA_PORT:-8083}"
    python3 /run/osyr/relay.py 127.0.0.1 "${OSYR_LLAMA_PORT:-8083}" /run/osyr/llama.sock &
fi
[ $# -gt 0 ] && exec "$@"
exec osyr-chat
