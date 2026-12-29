#!/bin/sh
# OSYR — checks inside the image (run by tests/run.py over the serial
# console, as the osyr user). Each one prints "PASS name" or
# "FAIL name: detail". All test data goes to /run or /tmp: the VM boots in
# snapshot mode and nothing is left when it shuts down.
# Variables: HOST (the VPS as seen from QEMU), GITPORT, MOCKPORT, PW (password).
# Every section starts with '# --- [name]': 'make test-vm ONLY=name,name' runs only those
# (tests/run.py cuts the script there), so a section must not need an earlier one.
HOST=${HOST:-10.0.2.2}; PW=${PW:-osyr}
# The person under test: whoever runs the script (the USB stick: osyr; the two-person installed disk: each of them in
# turn, see [multiuser]). Checks use $ME, $HOME and $(id -u), never the name osyr, /home/osyr or uid 1000.
# TAG (default empty) is put in front of every check name, so the same section run by two people reports twice;
# ROLE is admin or other (only [multiuser] sets it), OTHER is the other person's name and OTHER_PW its password.
ME=$(id -un); TAG=${TAG:-}; ROLE=${ROLE:-}; OTHER=${OTHER:-}; OTHER_PW=${OTHER_PW:-}
S() { echo "$PW" | sudo -S -p "" "$@"; }
pass() { echo "PASS $TAG$1"; }
# (the detail on one line: tests/run.py keeps a FAIL line up to its first newline)
fail() { echo "FAIL $TAG$1: $(printf '%s' "$2" | tr '\n' ' ')"; }
check() { # check <name> <command...>: PASS if the command exits with 0
    n="$1"; shift
    if out=$("$@" 2>&1); then pass "$n"; else fail "$n" "$(echo "$out" | tail -2 | tr '\n' ' ')"; fi
}
wj() { python3 -c 'import json,sys; d=json.loads(sys.stdin.read().strip().splitlines()[-1]); print(eval(sys.argv[1]))' "$1"; }
jcode() { python3 -c 'import json,sys; print(json.loads(sys.stdin.read().strip().splitlines()[-1]).get("code"))'; }

# Without KVM the VM is slow: swayidle would lock the session after 5 min and sway
# does not allow capturing a locked screen. Paused during the checks.
pkill -STOP -x swayidle

# --- [system] System ---------------------------------------------------------------------
# No dependency cycles at boot: systemd breaks them by dropping jobs
# (with osyr-zram badly ordered, the /tmp mount was lost)
cyc=$(journalctl -b --no-pager | grep -c 'ordering cycle')
[ "$cyc" = 0 ] && [ "$(findmnt -n -o FSTYPE /tmp)" = tmpfs ] && pass boot-no-cycles || \
    fail boot-no-cycles "$cyc cycle(s); /tmp is $(findmnt -n -o FSTYPE /tmp)"
# Compressing a folder the ways people type it: zip, and tar with -z, -J and -j
ad=$(mktemp -d) && mkdir "$ad/f" && echo hello > "$ad/f/a.txt" && (cd "$ad" && zip -qr f.zip f && tar -czf f.tar.gz f &&
    tar -cJf f.tar.xz f && tar -cjf f.tar.bz2 f && mkdir out && tar -xf f.tar.gz -C out && unzip -q f.zip -d out2) 2>/tmp/arch.err
[ "$(cat "$ad/out/f/a.txt" 2>/dev/null)$(cat "$ad/out2/f/a.txt" 2>/dev/null)" = hellohello ] && [ -s "$ad/f.tar.xz" ] && [ -s "$ad/f.tar.bz2" ] \
    && pass archive-tools || fail archive-tools "$(tr '\n' ' ' < /tmp/arch.err | cut -c1-200)"
rm -rf "$ad"
[ -z "$(systemctl --failed --no-legend)" ] && pass services-ok || fail services-ok "$(systemctl --failed --no-legend | tr '\n' ' ')"
[ "$(systemctl is-active sshd)" != active ] && pass sshd-off || fail sshd-off "sshd is running"
# The root takes the whole device, as on a USB stick: osyr-growroot grew it at boot (the VM's disk
# is 16 GiB, the image 7; on 8 Dec the box had 442 MB left in the 7 GiB root)
gr=$(python3 -c '
import os, subprocess as s
src = s.run(["findmnt", "-n", "-o", "SOURCE", "/"], capture_output=True, text=True).stdout.strip()
d = os.path.basename(os.path.dirname(os.path.realpath("/sys/class/block/" + os.path.basename(src))))
disk = int(open(f"/sys/class/block/{d}/size").read()) * 512
st = os.statvfs("/")
fs = st.f_blocks * st.f_frsize
print("ok" if disk > 8 * 2**30 and fs >= 0.9 * disk else "no", f"root {fs / 2**30:.1f} GiB of a {disk / 2**30:.1f} GiB disk,",
      f"{st.f_bavail * st.f_frsize / 2**30:.1f} GiB free")' 2>&1)
gl=$(S journalctl -b -u osyr-growroot -o cat --no-pager 2>/dev/null | grep 'osyr-growroot:' | tail -1)
echo "INFO disk: ${gr#* } | $gl"
[ "${gr%% *}" = ok ] && [ "$(systemctl is-active osyr-growroot)" != failed ] && pass disk-grown || \
    fail disk-grown "${gr#* } | $gl"
# The image is whole. Its language model, its speech model, its voices and the token of the
# problem reports are files of the build tree that git does not keep: a build from a tree
# without them ends well all the same, with only a warning.
miss=""
ls /usr/share/osyr/models/*.gguf >/dev/null 2>&1 || miss="$miss language-model"
{ ls /usr/share/osyr/models/stt/cohere-*.gguf && ls /usr/share/osyr/models/stt/mmproj-*.gguf; } >/dev/null 2>&1 || miss="$miss speech-model"
{ [ -s /usr/share/osyr/models/piper/es/model.onnx ] && [ -s /usr/share/osyr/models/piper/en/model.onnx ]; } || miss="$miss voices"
S test -s /etc/osyr/diag.token || miss="$miss report-token"
[ -z "$miss" ] && pass image-complete || fail image-complete "missing:$miss"
# Nothing of the system is open for writing to every program (only the two folders for temporary files)
# (a service's own folder for temporary files does not count when only root can enter the one above it)
ww=$(S find / -xdev -perm -0002 ! -type l 2>/dev/null | grep -v -x -e /tmp -e /var/tmp | while read -r p; do
    case "$p" in /var/tmp/systemd-private-*/tmp) [ "$(S stat -c '%U %a' "${p%/tmp}")" = "root 700" ] && continue ;; esac
    echo "$p"; done | head -20 | tr '\n' ' ')
[ -z "$ww" ] && [ "$(stat -c '%U %a' /etc/network 2>/dev/null)" = "root 755" ] && pass nothing-open-to-all || \
    fail nothing-open-to-all "$ww / /etc/network: $(stat -c '%U %a' /etc/network 2>&1)"
# Firewall: table loaded and input closed by default (output is tested by
# every check that downloads something from the VPS)
fw=$(S nft list chain inet osyr input 2>&1)
echo "$fw" | grep -q 'policy drop' && pass firewall-on || fail firewall-on "$(systemctl is-active osyr-firewall) $(echo "$fw" | head -2 | tr '\n' ' ')"
S systemctl reload osyr-firewall && [ "$(S nft list tables | grep -c 'inet osyr')" = 1 ] && pass firewall-reload || fail firewall-reload "reload failed or duplicated table"
# 'osyr net firewall' reads the active rules with no password (sudoers.d/zz-osyr-firewall; the password is forgotten first)
sudo -k; fwr=$(osyr --json net firewall 2>&1)
echo "$fwr" | grep -q '"source": "active"' && echo "$fwr" | grep -q '"default": "blocked"' && pass firewall-readable || \
    fail firewall-readable "$(echo "$fwr" | cut -c1-200)"
open=$(ss -ltnuH 2>/dev/null | awk '{print $5}' | grep -vE '^(127\.|\[::1\]|.*%lo:|10\.0\.2\.15%.*:68$)' | tr '\n' ' ')
# mDNS (udp 5353) is Avahi's, for finding printers and scanners (v0.47.0); allowed only when Avahi owns it
avahi_only=$(S ss -lunpH 'sport = :5353' 2>/dev/null | grep -v 'avahi-daemon' | awk '{print $5}' | tr '\n' ' ')
open=$(echo "$open" | tr ' ' '\n' | grep -vE '^(0\.0\.0\.0|\[::\]|\*):5353$' | tr '\n' ' ' | sed 's/ *$//')
open="$open${avahi_only:+ not-avahi:$avahi_only}"
[ -z "$open" ] && pass no-open-ports || fail no-open-ports "$open"
grep -q '^COMMIT=' /etc/osyr/build-info && pass build-info || fail build-info "missing"
# 'osyr version' says what build-info and os-release say (the OSYR version, not Buildroot's)
bv=$(sed -n 's/^VERSION=//p' /etc/osyr/build-info)
ov=$(osyr --json version 2>&1 | sed -n 's/.*"version": "\([^"]*\)".*/\1/p')
rel() { sed -n "s/^$1=//p" /etc/os-release | tr -d '"'; }
[ -n "$bv" ] && [ "$ov" = "$bv" ] && [ "$(rel VERSION_ID)" = "$bv" ] && [ "$(rel VERSION)" = "$bv" ] && [ "$(rel NAME)" = OSYR ] \
    && [ "$(rel PRETTY_NAME)" = "OSYR $bv" ] && [ -n "$(rel BUILDROOT_VERSION)" ] \
    && pass osyr-version || fail osyr-version "build-info=$bv osyr version=$ov os-release=$(rel NAME) $(rel VERSION_ID) ($(rel PRETTY_NAME)) buildroot=$(rel BUILDROOT_VERSION)"
# (BusyBox's passwd has no -S: the status is read from /etc/shadow)
[ -n "$(S grep '^root:' /etc/shadow | cut -d: -f2)" ] && pass root-status || fail root-status "no root entry in shadow"
command -v chpasswd >/dev/null && pass chpasswd-present || fail chpasswd-present "osyr-firstboot needs it"
# Not in the input group (raw keyboard); suspend without a password only with that command
! id -nG | grep -qw input && pass no-input-group || fail no-input-group "$(id -nG)"
# (only that command without a password: poweroff still asks for it via wheel)
nopw=$(sudo -n -l 2>/dev/null | grep -o 'NOPASSWD: .*')
echo "$nopw" | grep -qx 'NOPASSWD: /usr/bin/systemctl suspend' && ! echo "$nopw" | grep -q 'systemctl \*\|ALL$\|poweroff' \
    && pass suspend-allowed || fail suspend-allowed "$(sudo -n -l 2>&1 | tail -3 | tr '\n' ' ')"
# (v0.60, docs/MULTIUSER-PLAN.md 2.6: every person may send a problem report, so the group is osyr-people; no service
# and no other account reads it)
[ "$(stat -c '%a %U:%G' /etc/osyr/diag.token)" = "640 root:osyr-people" ] && pass diag-token-private || fail diag-token-private "$(stat -c '%a %U:%G' /etc/osyr/diag.token)"
# The VM has a serial port (type 16550A): osyr-uart.conf's condition must keep its getty
[ "$(systemctl is-active serial-getty@ttyS0)" = active ] && pass serial-getty || fail serial-getty "$(systemctl is-active serial-getty@ttyS0)"
# The agent's model loads on demand (osyr-llama-wake): wake it and wait for it, so the checks below find it
wake_model() { python3 -c 'import socket; s = socket.socket(socket.AF_UNIX); s.settimeout(600); s.connect("/run/osyr-llama-guard/wake.sock"); print(s.recv(16))' >/dev/null 2>&1; }
wake_model
# Stable history for the prompt cache (template generated by osyr-llama)
llargs=$(tr '\0' ' ' < /proc/$(pidof llama-server | cut -d' ' -f1)/cmdline 2>/dev/null)
echo "$llargs" | grep -q -- '--chat-template-file' && pass llama-stable-template || \
    fail llama-stable-template "$(echo "$llargs" | cut -c1-200)"
# On-demand vision: the agent without the projector and the vision socket listening
echo "$llargs" | grep -q -- '--mmproj' && fail llama-no-mmproj "$(echo "$llargs" | cut -c1-200)" || pass llama-no-mmproj
[ "$(systemctl is-active osyr-llama-vision-proxy.socket)" = active ] && pass vision-socket || \
    fail vision-socket "$(systemctl is-active osyr-llama-vision-proxy.socket)"
# Emoji in colour: the terminal's font falls back to Noto Color Emoji (not boxes,
# not DejaVu Sans's black-and-white ones)
fb=$(fc-match -s "DejaVu Sans Mono" family | awk '!s[$0]++' | sed -n 2p)
[ "$fb" = "Noto Color Emoji" ] && fc-list ':charset=1f680' family | grep -q 'Noto Color Emoji' \
    && pass emoji-font || fail emoji-font "fallback: $fb"

# --- [factory] The factory password (osyr/osyr): the image as it ships, before the first start -----
# (the checks that need the password still to be the factory one run only if PW is osyr)
! grep -q nullok /etc/pam.d/system-auth /etc/pam.d/login /etc/pam.d/sudo && pass factory-pam-no-nullok || \
    fail factory-pam-no-nullok "$(grep -n nullok /etc/pam.d/system-auth /etc/pam.d/login /etc/pam.d/sudo | tr '\n' ' ')"
# (and no other file lets an empty password in: a package can bring its own, as sudo did)
! grep -rqE '^auth.*nullok' /etc/pam.d/ && pass pam-no-empty-password || \
    fail pam-no-empty-password "$(grep -rnE '^auth.*nullok' /etc/pam.d/ | tr '\n' ' ')"
# libcrypt through ctypes reads the real hash in this image (it is what osyr-install and the boot check use)
r=$(S python3 -I -c 'import sys; sys.path.insert(0, "/usr/lib/osyr")
from osyr import factorypw
h = factorypw.shadow_hash("osyr")
print(factorypw.matches(h, sys.argv[1]), factorypw.matches(h, sys.argv[1] + "x"), factorypw.is_factory("osyr") is True)' "$PW" 2>&1 | tail -1)
[ "$r" = "True False $([ "$PW" = osyr ] && echo True || echo False)" ] && pass factory-hash-check || fail factory-hash-check "$r"
systemctl is-enabled osyr-factory-check.service osyr-factory-check.path >/dev/null 2>&1 && \
    [ "$(systemctl is-active osyr-factory-check.path)" = active ] && pass factory-check-units || \
    fail factory-check-units "$(systemctl is-enabled osyr-factory-check.service osyr-factory-check.path 2>&1 | tr '\n' ' ')"
# the check ran at boot and left its marker (an ordinary user can tell "checked" from "no check ran");
# the plain file that starts the two units where a code update brought them, without links, is there
[ -f /run/osyr/factory-checked ] && [ ! -L /run/osyr/factory-checked ] && [ ! -s /run/osyr/factory-checked ] && \
    [ "$(stat -c '%U %a' /run/osyr/factory-checked)" = "root 644" ] && pass factory-checked-marker || \
    fail factory-checked-marker "$(ls -l /run/osyr/ 2>&1 | tr '\n' ' ')"
[ "$(systemctl is-active osyr-factory-check.path)" = active ] && pass factory-check-path-active || \
    fail factory-check-path-active "$(systemctl is-active osyr-factory-check.path)"
d=/etc/systemd/system/multi-user.target.d/10-osyr-factory-check.conf
[ -f "$d" ] && [ ! -L "$d" ] && grep -q '^Wants=osyr-factory-check.service osyr-factory-check.path$' "$d" && \
    systemctl show -p Wants multi-user.target | grep -q 'osyr-factory-check.path' && pass factory-check-dropin || \
    fail factory-check-dropin "$(ls -l "$d" 2>&1)"
r=$(python3 -I -c 'import sys; sys.path.insert(0, "/usr/lib/osyr")
from osyr import factorypw
print(factorypw.root_safe())' 2>&1 | tail -1)
[ "$r" = "$([ "$PW" = osyr ] && echo False || echo True)" ] && pass factory-root-safe-as-user || fail factory-root-safe-as-user "$r"
if [ "$PW" = osyr ]; then
    # the boot check left its flag (account names, no hash) and `osyr sys status` says what to do
    f=$(cat /run/osyr/factory-password 2>/dev/null | tr '\n' ' ')
    [ "$f" = "osyr root " ] && pass factory-flag-at-boot || fail factory-flag-at-boot "$f"
    osyr sys status 2>&1 | grep -q 'factory password.*osyr-firstboot --force' && pass factory-status-warns || \
        fail factory-status-warns "$(osyr sys status 2>&1 | tail -2 | tr '\n' ' ')"
    # the installer refuses, with the way forward, before it looks at any disk
    out=$(S osyr-install --disk /dev/vdz --confirm vdz --no-encrypt 2>&1); rc=$?
    # (v0.60: only root's factory password stops it, the stick's own account is not copied; the way forward is the
    # first start, or locking root with usermod: /usr/bin/passwd is OSYR's wrapper and refuses root)
    [ $rc = 1 ] && echo "$out" | grep -q 'factory password' && echo "$out" | grep -q 'osyr-firstboot --force' && \
        echo "$out" | grep -q 'sudo usermod -L root' && \
        pass factory-install-refuses || fail factory-install-refuses "rc=$rc $(echo "$out" | tail -2 | tr '\n' ' ')"
    # the wizard: the question about the password is not optional (its answers are driven in tests/run.py: firstboot)
    ! sed -n '/^def set_password/,/^def disclaimer/p' /usr/bin/osyr-firstboot | grep -q 'Y/n' && \
        pass factory-wizard-no-optional-question || fail factory-wizard-no-optional-question "the password step still asks"
fi

# --- M6 begin --- First start split: machine steps once (administrator), personal steps per person (mu-m6)
# The password rule the helper, the installer and the wizard share (12 characters, common passwords, the name)
r=$(python3 -I -c 'import sys; sys.path.insert(0, "/usr/lib/osyr")
from osyr import factorypw, multiuser
print(factorypw.MIN_LEN == multiuser.PASSWORD_MIN_LEN == 12,
      [(factorypw.refusal_code(p, "ana") or ("OK",))[0] for p in ("short1", "osyrosyrosyr", "ana123456789", "qwertyuiop12", "aaaaaaaaaaaa", "password1234", "correct-horse-9")])' 2>&1 | tail -1)
[ "$r" = "True ['LENGTH', 'FACTORY', 'NAME', 'KEYBOARD', 'REPEATED', 'COMMON', 'OK']" ] && pass firstboot-password-rule || \
    fail firstboot-password-rule "$r"
# the person's password goes through the helper, never chpasswd, on an installed disk
grep -q 'homekey("passwd"' /usr/bin/osyr-firstboot && grep -q 'MACHINE_FLAG' /usr/bin/osyr-firstboot && \
    pass firstboot-split-present || fail firstboot-split-present "no homekey passwd / machine flag in osyr-firstboot"
if [ -e /etc/osyr/install.conf ]; then
    # an installed disk: a person who is not the first one sees only the personal steps once the machine is set up
    second=$(awk -F: '$3>=1000 && $3<60000 {print $1}' /etc/passwd | sort | sed -n 2p)
    if [ -n "$second" ] && [ -e /var/lib/osyr/machine-setup-done ]; then
        r=$(runuser -u "$second" -- python3 -I -c 'import sys, importlib.machinery, importlib.util
l = importlib.machinery.SourceFileLoader("fb", "/usr/bin/osyr-firstboot")
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("fb", l)); l.exec_module(m)
sys.argv = ["osyr-firstboot"]
k, steps, machine = m.plan()
print(k, [f.__name__ for f in steps], len(machine))' 2>&1 | tail -1)
        [ "$r" = "person ['personal_password', 'set_own_language', 'set_keyboard', 'set_look', 'own_assistant'] 0" ] && \
            pass firstboot-second-person-personal-only || fail firstboot-second-person-personal-only "$r"
    fi
    [ -e /var/lib/osyr/machine-setup-done ] && [ "$(stat -c '%U' /var/lib/osyr/machine-setup-done)" = root ] && \
        pass firstboot-machine-flag-root || fail firstboot-machine-flag-root "$(ls -l /var/lib/osyr/machine-setup-done 2>&1)"
else
    # the stick: one person, one run, the factory-password flow as before; no machine flag
    r=$(python3 -I -c 'import sys, importlib.machinery, importlib.util
l = importlib.machinery.SourceFileLoader("fb", "/usr/bin/osyr-firstboot")
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("fb", l)); l.exec_module(m)
sys.argv = ["osyr-firstboot"]
k, steps, machine = m.plan()
print(k, [f.__name__ for f in steps], len(machine))' 2>&1 | tail -1)
    [ "$r" = "stick ['set_language', 'set_keyboard', 'set_timezone', 'set_password', 'network', 'assistant'] 0" ] && \
        pass firstboot-stick-unchanged || fail firstboot-stick-unchanged "$r"
fi
# --- M6 end ---

# --- [login] The console login on tty1: the stick logs in by itself every time (3.3); the installed
# cases (unencrypted: password at start; encrypted: automatic once) are checked by tests/run.py on the disk
[ -x /usr/lib/osyr/osyr-getty ] && [ "$(/usr/lib/osyr/osyr-getty --decide)" = "autologin osyr" ] && [ ! -e /etc/osyr/install.conf ] \
    && pass login-stick-decision || fail login-stick-decision "$(/usr/lib/osyr/osyr-getty --decide 2>&1)"
# (once the login is done there is no agetty left on tty1: what shows it is the session it opened)
[ "$(ps -o user= -t tty1 | sort -u | tr -d ' \n')" = osyr ] && ! ps -eo args | grep -q '[a]getty.*tty1' \
    && [ ! -e /run/osyr/autologin-done ] \
    && pass login-stick-automatic || fail login-stick-automatic "$(ps -o user=,args= -t tty1 | tr '\n' ' ')"
[ "$(systemctl show getty@tty1 -p ExecStart --value | grep -c 'osyr-getty')" -ge 1 ] && pass login-getty-wrapper || \
    fail login-getty-wrapper "$(systemctl show getty@tty1 -p ExecStart --value | cut -c1-200)"
# The graphical login screen (10 Dec 2026): its pieces, its account, the decision on an installed disk, the
# person's home closed to it, no IP for it, and the session's copy of the look (written at this login)
[ -x /usr/bin/greetd ] && [ -x /usr/bin/cage ] && [ -x /usr/lib/osyr/osyr-greeter ] && [ -r /etc/greetd/osyr.toml ] \
    && pass login-screen-pieces || fail login-screen-pieces "$(ls -l /usr/bin/greetd /usr/bin/cage 2>&1 | tr '\n' ' ')"
# (the image has no getent: /etc/passwd is read directly)
[ "$(grep '^osyr-greeter:' /etc/passwd | cut -d: -f3,7)" = "970:/bin/false" ] && [ -z "$(id -Gn osyr-greeter | tr ' ' '\n' | grep -vx osyr-greeter)" ] \
    && pass login-screen-account || fail login-screen-account "$(grep '^osyr-greeter:' /etc/passwd) $(id osyr-greeter 2>&1)"
lt=$(mktemp -d) && printf 'ENCRYPTED=no\n' > "$lt/install.conf"
r=$(OSYR_INSTALL_INFO="$lt/install.conf" OSYR_GREETER_FAILED="$lt/none" /usr/lib/osyr/osyr-getty --decide-screen)
[ "$r" = graphical ] && pass login-screen-decision-installed || fail login-screen-decision-installed "$r"
[ "$(/usr/lib/osyr/osyr-getty --decide-screen)" = "text autologin" ] && pass login-screen-not-on-stick || \
    fail login-screen-not-on-stick "$(/usr/lib/osyr/osyr-getty --decide-screen)"
rm -rf "$lt"
lh=$(S -u osyr-greeter ls "$HOME" 2>&1 >/dev/null)
[ "$(stat -c %a "$HOME")" = 700 ] && case $lh in *"Permission denied"*) true ;; *) false ;; esac \
    && pass login-screen-no-home || fail login-screen-no-home "$(stat -c %a "$HOME"): $lh"
systemctl show user-970.slice -p IPAddressDeny --value | grep -q . && pass login-screen-no-ip || \
    fail login-screen-no-ip "$(systemctl show user-970.slice -p IPAddressDeny 2>&1)"
[ "$(systemctl show user-970.slice -p DevicePolicy --value)" = closed ] && pass login-screen-devices || \
    fail login-screen-devices "$(systemctl show user-970.slice -p DevicePolicy -p DeviceAllow 2>&1)"
fl=$(S python3 -I -c 'import sys; sys.path.insert(0, "/usr/lib/osyr"); from osyr import login; print(len(login.socket_filter()))' 2>&1)
[ "$fl" = 112 ] && pass login-screen-socket-filter || fail login-screen-socket-filter "$fl"
grep -q '^deny = 10' /etc/security/faillock.conf && grep -q 'pam_faillock.so preauth' /etc/pam.d/login \
    && grep -q 'pam_faillock.so preauth' /etc/pam.d/greetd && [ -x /usr/lib/osyr/osyr-login-locked ] \
    && pass login-faillock || fail login-faillock "$(grep -c faillock /etc/pam.d/login /etc/pam.d/greetd 2>&1)"
# (v0.60: every person's programs end at logout, so their home can be locked; was KillOnlyUsers=osyr-greeter)
# (logind's running value: the image has no systemd-analyze)
klp=$(busctl get-property org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager KillUserProcesses 2>&1)
[ "$klp" = "b true" ] && pass login-screen-leftovers-ended || fail login-screen-leftovers-ended "KillUserProcesses: $klp"
[ "$(grep -v '^#' /etc/pam.d/greetd | grep .)" = "$(grep -v '^#' /etc/pam.d/login | grep .)" ] \
    && pass login-screen-same-pam || fail login-screen-same-pam "differs"
for i in $(seq 30); do [ -s /var/lib/osyr/login-look.conf ] && break; sleep 1; done
[ "$(stat -c %U:%a /var/lib/osyr/login-look.conf 2>&1)" = root:644 ] && grep -qx 'THEME=[a-z]*' /var/lib/osyr/login-look.conf \
    && grep -q '"tool": "login-look"' ~/.local/state/osyr/tools.log \
    && pass login-screen-look-copied || fail login-screen-look-copied "$(cat /var/lib/osyr/login-look.conf 2>&1 | tr '\n' ' ')"

# --- M2 begin ---
# Several people (docs/MULTIUSER-PLAN.md 2.2, 2.3.2): the stick still logs in its one person (in osyr-people, its
# plain home opened as is); the home module only in the two login stacks, never in sudo; the notice of a locked home
# comes from /usr and ends by itself
[ "$(/usr/lib/osyr/osyr-getty --people)" = osyr ] && id -nG osyr | grep -qw osyr-people \
    && pass login-people-stick || fail login-people-stick "$(/usr/lib/osyr/osyr-getty --people 2>&1 | tr '\n' ' ') / $(id -nG osyr)"
grep -q '^auth.*pam_osyr_home.so stash' /etc/pam.d/greetd && grep -q '^session.*pam_osyr_home.so open' /etc/pam.d/login \
    && ! grep -v '^#' /etc/pam.d/sudo | grep -q pam_osyr_home && [ -e /usr/lib/security/pam_osyr_home.so ] \
    && pass login-pam-home-module || fail login-pam-home-module "$(grep -c pam_osyr_home /etc/pam.d/greetd /etc/pam.d/login /etc/pam.d/sudo 2>&1 | tr '\n' ' ')"
[ -z "$OSYR_HOME_LOCKED" ] && pass login-stick-home-not-locked || fail login-stick-home-not-locked "OSYR_HOME_LOCKED=$OSYR_HOME_LOCKED"
out=$(/usr/bin/osyr-session --locked-home </dev/null 2>&1); rc=$?
[ "$rc" = 0 ] && printf '%s' "$out" | grep -q -e 'could not be opened' -e 'No se pudo abrir' -e "n'a pas pu" -e "No s'ha pogut" \
    -e 'konnte nicht' -e 'Non è stato' -e 'Não foi possível' \
    && pass login-locked-notice || fail login-locked-notice "rc=$rc $(printf '%s' "$out" | tail -c 200)"
# --- M2 end ---

# --- [network] Network ---------------------------------------------------------------------
check net-status osyr net status
[ "$(osyr net status --json | jcode)" = OK ] && pass net-json || fail net-json "not OK"

# The wifi finder (osyr-wififind; docs/MILESTONE-0.md, 17 Dec 2026) with no wifi device yet: running as its own account,
# idle (it started, said so, and has nothing to look for), not restarted
[ "$(systemctl is-active osyr-wififind.service)" = active ] && [ "$(systemctl show -p NRestarts --value osyr-wififind.service)" = 0 ] \
    && pass wififind-idle-no-hardware || fail wififind-idle-no-hardware "$(systemctl is-active osyr-wififind.service) restarts=$(systemctl show -p NRestarts --value osyr-wififind.service)"
[ "$(ps -o user= -p "$(systemctl show -p MainPID --value osyr-wififind.service)" 2>/dev/null | tr -d ' ')" = osyr-wififind ] \
    && [ "$(id -nG osyr-wififind)" = osyr-wififind ] && [ -f /etc/dbus-1/system.d/osyr-wififind.conf ] && pass wififind-own-account || fail wififind-own-account "$(id osyr-wififind 2>&1)"
S journalctl -b -t osyr-wififind -o cat --no-pager 2>/dev/null | grep -q '"ev":"start"' && pass wififind-says-start || fail wififind-says-start "$(S journalctl -b -t osyr-wififind -o cat --no-pager 2>&1 | tail -2 | tr '\n' ' ')"
# Wifi with virtual radios: wlan1 access point with DHCP, wlan0 station
S modprobe mac80211_hwsim radios=2 && sleep 4
printf '[Match]\nName=wlan1\n[Network]\nAddress=192.168.80.1/24\nDHCPServer=yes\n' > /tmp/ap.network
S mkdir -p /run/systemd/network && S cp /tmp/ap.network /run/systemd/network/10-osyr-test-ap.network
S networkctl reload; iwctl device wlan1 set-property Mode ap; sleep 2
# The test access point's DHCP server is on this same VM: the
# firewall (client only) would block its requests. Opened only on wlan1.
S nft add rule inet osyr input iifname wlan1 udp dport 67 accept
iwctl ap wlan1 start OSYR-TEST testpass123; sleep 2; S networkctl reconfigure wlan1; sleep 3
osyr net wifi scan | grep -q OSYR-TEST && pass wifi-scan || fail wifi-scan "OSYR-TEST not found"
[ "$(osyr net wifi connect OSYR-TEST --json | jcode)" = WIFI_NEEDS_PASSWORD ] && pass wifi-needs-password || fail wifi-needs-password "?"
# Approximate name (as the model or voice writes it): finds OSYR-TEST
[ "$(osyr net wifi connect "osyr test" --json | jcode)" = WIFI_NEEDS_PASSWORD ] && pass wifi-fuzzy-ssid || fail wifi-fuzzy-ssid "?"
# The password via stdin (used by the chat and the first boot) and to iwctl at its prompt:
# no process carries it on the command line while connecting
pwwatch() { ( end=$(($(date +%s)+60)); while [ "$(date +%s)" -lt $end ]; do
    for f in /proc/[0-9]*/cmdline; do tr '\0' ' ' < "$f" 2>/dev/null; echo; done | grep -E "$1" | grep -v grep >> /tmp/pwleak
    done ) & W=$!; }
pwwatch 'wrongpass1|testpass123'
[ "$(echo wrongpass1 | osyr net wifi connect OSYR-TEST --password-stdin --json | jcode)" = WIFI_AUTH_FAILED ] && pass wifi-bad-password || fail wifi-bad-password "?"
[ "$(echo short | osyr net wifi connect OSYR-TEST --password-stdin --json | jcode)" = WIFI_AUTH_FAILED ] && pass wifi-short-password || fail wifi-short-password "?"
S ls /var/lib/iwd | grep -q OSYR-TEST && fail wifi-no-residue "profile saved after failure" || pass wifi-no-residue
r=$(echo testpass123 | osyr net wifi connect OSYR-TEST --password-stdin --json); [ "$(echo "$r" | jcode)" = OK ] && pass wifi-connect || fail wifi-connect "$r"
kill $W 2>/dev/null
[ ! -s /tmp/pwleak ] && pass wifi-password-not-in-argv || fail wifi-password-not-in-argv "$(sort -u /tmp/pwleak | head -2 | tr '\n' ' ')"
python3 -c "import runpy; print(runpy.run_path('/usr/bin/osyr-status')['line']())" | grep -q "WIFI OSYR-TEST" && pass bar-wifi || fail bar-wifi "bar"
# The agent connects: the password is typed without echo (first wrong, then right) and the
# model does not see it. The network is forgotten so that it asks for it.
iwctl station wlan0 disconnect; iwctl known-networks OSYR-TEST forget
cat > /tmp/wifi-drive.py <<'PYEOF'
import os, pty, re, sys, time
pid, fd = pty.fork()
if pid == 0:
    os.execvp("python3", ["python3", "-c", "import importlib.machinery as M, importlib.util as U, json\n"
        "l=M.SourceFileLoader('c','/usr/bin/osyr-chat'); m=U.module_from_spec(U.spec_from_loader('c',l)); l.exec_module(m)\n"
        "print('RESULT', json.dumps(m.run_osyr('net wifi connect \"osyr test\" --password frommodel')))"])
import select
out = b""
def wait(pat, t=300):
    # (select: a read that never comes must end the wait; on 17 Dec 2026 a blocking read held the whole run for hours)
    global out
    end, start = time.time() + t, len(out)
    while time.time() < end:
        if select.select([fd], [], [], 5)[0]:
            try:
                out += os.read(fd, 4096)
            except OSError:
                break
        m = re.search(pat, out[start:])
        if m:
            return m
    print("TIMEOUT", pat, out.decode(errors="replace")[-300:]); sys.exit(1)
wait(rb'Password for wifi "OSYR-TEST"'); os.write(fd, b"wrongpass1\n")
wait(rb'Wrong password\. Password for wifi'); os.write(fd, b"testpass123\n")
# (without KVM on a loaded host the handshake with the right password can time out, and the chat then asks a third
# time, as for a wrong one: the right password once more)
if wait(rb"RESULT .*\n|Wrong password\. Password for wifi").group(0).startswith(b"Wrong"):
    os.write(fd, b"testpass123\n")
    wait(rb"RESULT .*\n")
text = out.decode(errors="replace")
print("SHOWN" if "testpass123" in text or "wrongpass1" in text else "HIDDEN")
print(text[text.index("RESULT"):].splitlines()[0])
PYEOF
r=$(python3 /tmp/wifi-drive.py 2>&1)
echo "$r" | grep -q HIDDEN && echo "$r" | grep -q '"code": "OK"' && pass agent-wifi-password || fail agent-wifi-password "$(echo "$r" | tail -2 | tr '\n' ' ')"
check wifi-disconnect osyr net wifi disconnect
# The finder sees the saved network (the access point is on) once disconnected: a look line with known#1 seen. This also
# proves the whole chain in the sandbox: gdbus monitor wakes the service (the disconnect is the only thing that makes it
# look: it was asleep while connected, with a 10-minute safety look), it talks to iwd as its own account through
# etc/dbus-1/system.d/osyr-wififind.conf, and the confinement (AF_UNIX and AF_NETLINK only) lets gdbus and busctl work. The lines are
# JSON with sorted keys, so they are parsed, not grepped. Waits up to 40 s.
saw=no
for i in $(seq 20); do
    if S journalctl -b -t osyr-wififind -o cat --no-pager 2>/dev/null | python3 -c '
import json, sys
for ln in sys.stdin:
    try:
        e = json.loads(ln)
    except ValueError:
        continue
    if e.get("ev") == "look" and any(k.get("id") == "known#1" and k.get("seen") is True for k in e.get("known", [])):
        sys.exit(0)
sys.exit(1)'; then saw=yes; break; fi
    sleep 2
done
[ "$saw" = yes ] && pass wififind-sees-saved-network || fail wififind-sees-saved-network "$(S journalctl -b -t osyr-wififind -o cat --no-pager 2>&1 | tail -3 | tr '\n' ' ')"
S journalctl -b -t osyr-wififind -o cat --no-pager 2>/dev/null | grep -Eq '"ev":"error"|"do":"reset"' \
    && fail wififind-no-error-no-reset "$(S journalctl -b -t osyr-wififind -o cat --no-pager 2>&1 | grep -E '"ev":"error"|"do":"reset"' | head -2 | tr '\n' ' ')" || pass wififind-no-error-no-reset
# The radio trace (17 Dec 2026): the look lines carry a radio object (sysfs and iw reads as its own account, no root) and
# the extra questions did not fail for a missing or refused iw (a diag_error of kind denied, missing or noexec).
S journalctl -b -t osyr-wififind -o cat --no-pager 2>/dev/null | python3 -c '
import json, sys
ok = bad = False
for ln in sys.stdin:
    try:
        e = json.loads(ln)
    except ValueError:
        continue
    if e.get("ev") == "look" and isinstance(e.get("radio"), dict) and "rfkill" in e["radio"] and "reg" in e["radio"]:
        ok = True
    if e.get("ev") == "diag_error" and e.get("kind") in ("denied", "missing", "noexec", "no_interface"):
        bad = True
sys.exit(0 if ok and not bad else 1)' && pass wififind-radio-trace || fail wififind-radio-trace "$(S journalctl -b -t osyr-wififind -o cat --no-pager 2>&1 | grep -E 'diag_error|\"radio\"' | head -2 | cut -c1-300 | tr '\n' ' ')"
S journalctl -b -t osyr-wififind -o cat --no-pager 2>/dev/null | grep -q 'OSYR-TEST' && fail wififind-no-network-name "a network's name is in the trace" || pass wififind-no-network-name

# --- [sound] Sound -------------------------------------------------------------------------
for u in pipewire pipewire-pulse wireplumber; do
    [ "$(systemctl --user is-active $u)" = active ] && pass "audio-$u" || fail "audio-$u" "$(systemctl --user is-active $u)"
done
# User services only: the system ones opened the card and left no microphone (HP 15s)
sysaudio=$(systemctl list-units --no-legend --plain 'pipewire*' 'wireplumber*' | awk '{print $1}' | tr '\n' ' ')
[ -z "$sysaudio" ] && pass audio-no-system-pipewire || fail audio-no-system-pipewire "$sysaudio"
[ -f /usr/lib/spa-0.2/bluez5/libspa-bluez5.so ] && pass audio-bluetooth-plugin || fail audio-bluetooth-plugin "PipeWire built without bluez5"
check audio-status osyr audio status
check audio-volume osyr audio volume 60
pactl info 2>/dev/null | grep -q "on PipeWire" && pass audio-pulse-apps || fail audio-pulse-apps "pactl does not see PipeWire"
# The sound card itself, not PipeWire's stand-in (auto_null): since v0.60 the person reaches it only by logind's
# uaccess (no audio group), which needs systemd built with access lists (15 Dec 2026: everything played into nothing)
# ...and its cause, each on its own: systemd built with ACL (the 15 Dec image had a dependent's old copy without it)
# and the person on tty1 (seat0's active session) in the card's access list, as all of the seat's devices
systemctl --version | grep -q ' +ACL ' && pass audio-systemd-acl || fail audio-systemd-acl "$(systemctl --version | tail -1)"
grep -qF 'RUN{builtin}+="uaccess"' /usr/lib/udev/rules.d/73-seat-late.rules && pass audio-uaccess-rule || \
    fail audio-uaccess-rule "73-seat-late.rules without the uaccess builtin"
noacl=""
for d in /dev/snd/controlC0 /dev/snd/pcmC0D0p /dev/snd/pcmC0D0c /dev/dri/renderD128; do
    getfacl -cp "$d" 2>/dev/null | grep -q "^user:$(id -un):rw" || noacl="$noacl $d"
done
[ -z "$noacl" ] && pass seat-devices-access-list || \
    fail seat-devices-access-list "no access list for $(id -un) on:$noacl; $(loginctl list-sessions --no-legend | tr '\n' ';')"
sinks=$(pactl list sinks short 2>/dev/null | awk '{print $2}' | tr '\n' ' ')
echo "$sinks" | tr ' ' '\n' | grep -q '^alsa_output' && pass audio-card-reached || \
    fail audio-card-reached "sinks: $sinks; /dev/snd: $(ls -l /dev/snd/pcmC0D0p 2>&1)"
python3 - <<'EOF'
import math, struct, wave
with wave.open("/tmp/tone.wav", "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(48000)
    w.writeframes(b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * i / 48000))) for i in range(48000)))
EOF
# WirePlumber's own folder (22 Dec 2026: it started before the encrypted home opened, could not make it, never tried again,
# and "could not save stream-properties/default-routes" went on all session): made once the home is open, and
# nothing of the kind in this boot's journal of the person's WirePlumber (osyr-user-units restarts it once if it failed)
[ -d "${XDG_STATE_HOME:-$HOME/.local/state}/wireplumber" ] && pass audio-wireplumber-state-folder || \
    fail audio-wireplumber-state-folder "no ${XDG_STATE_HOME:-$HOME/.local/state}/wireplumber"
wpbad=$(journalctl --user -u wireplumber.service -b -o cat --no-pager 2>/dev/null | grep -ci 'could not save\|failed to create directory\|required key not available' || true)
# (an unreadable journal would count nothing, and osyr-user-units could not see the failure either)
[ -n "$(journalctl --user -u wireplumber.service -b -q -o cat --no-pager -n 1 2>/dev/null)" ] && pass audio-wireplumber-journal-readable || \
    fail audio-wireplumber-journal-readable "$(journalctl --user -u wireplumber.service -b -n 1 --no-pager 2>&1 | head -2 | tr '\n' ' ')"
# (a failure before the restart is in the journal too: count only what came after the last start)
wplast=$(journalctl --user -u wireplumber.service -b -o short-unix --no-pager 2>/dev/null | awk '/Started|started/{t=$1} END{print t+0}')
wpafter=$(journalctl --user -u wireplumber.service -b --since "@${wplast%.*}" -o cat --no-pager 2>/dev/null | grep -ci 'could not save\|failed to create directory\|required key not available' || true)
[ "${wpafter:-0}" = 0 ] && pass audio-wireplumber-saves-state || \
    fail audio-wireplumber-saves-state "$wpafter state folder failures after its last start ($wpbad in the boot)"
check audio-alsa-apps aplay -q -D default /tmp/tone.wav
check audio-test osyr audio test "sound test"
echo "hola" | espeak -v es --stdout | pw-play - && pass voice-speaks || fail voice-speaks "espeak | pw-play -"
# Voice choices: Spanish has 2 speakers; the choice is saved per user, and accurate
# listening uses the image's model (fast downloads 60 MB: not tested here)
[ "$(osyr --json audio voice status --lang es | wj 'd["data"]["speakers"]')" = 2 ] && pass voice-speakers || \
    fail voice-speakers "$(osyr audio voice status --lang es 2>&1 | head -2)"
[ "$(osyr --json audio voice status --lang es | wj 'd["data"]["voice"]')" = sharvard ] && pass voice-name || \
    fail voice-name "$(osyr --json audio voice status --lang es | wj 'd["data"]["voice"]')"
mkdir -p -m 700 ~/.config/osyr && echo '{"speaker": null}' > ~/.config/osyr/voice.json   # (0700, as OSYR makes it: [secstatus])
python3 -c 'import sys; sys.path.insert(0, "/usr/lib/osyr"); from osyr import voice; assert voice.speaker("es") == 1' 2>/tmp/voice-prefs.err && pass voice-prefs-damaged || \
    fail voice-prefs-damaged "$(tail -1 /tmp/voice-prefs.err)"
osyr audio voice speaker 2 --lang es --quiet >/dev/null && \
    [ "$(osyr --json audio voice status --lang es | wj 'd["data"]["speaker"]')" = 2 ] && pass voice-prefs-repaired || \
    fail voice-prefs-repaired "$(cat ~/.config/osyr/voice.json 2>&1)"
osyr audio voice speaker 1 --lang es --quiet >/dev/null && \
    [ "$(osyr --json audio voice status --lang es | wj 'd["data"]["speaker"]')" = 1 ] && pass voice-speaker-set || \
    fail voice-speaker-set "$(cat ~/.config/osyr/voice.json 2>&1)"
[ "$(osyr --json audio voice speaker 3 --lang es --quiet | jcode)" = VOICE_BAD_SPEAKER ] && pass voice-speaker-range || \
    fail voice-speaker-range "speaker 3 accepted"
[ "$(osyr --json audio voice status | wj 'd["data"]["listen_model"]')" = cohere-transcribe-2.0-nano-Q4_K_M.gguf ] && \
    [ "$(osyr --json audio voice status | wj '",".join(d["data"]["listen_languages"])')" = es,en,fr,de,it,pt ] && pass voice-listen-model || \
    fail voice-listen-model "$(osyr audio voice status 2>&1 | tail -2 | tr '\n' ' ')"
rm -f ~/.config/osyr/voice.json
check audio-mute osyr audio mute on
osyr audio status --json | grep -q '"muted": true' && pass audio-muted || fail audio-muted "not muted"
osyr audio mute off >/dev/null
# The microphone: 'audio mic mute|unmute' (and 'off|on'), and the old 'mute --mic off', which unmutes
if osyr audio status --json | grep -q '"input": {'; then
    [ "$(osyr audio mic mute --json | wj 'd["data"]["microphone"]')" = muted ] && \
        [ "$(osyr audio status --json | wj 'd["data"]["input"]["muted"]')" = True ] && pass audio-mic-mute || \
        fail audio-mic-mute "$(osyr audio status 2>&1 | tr '\n' ' ')"
    [ "$(osyr audio mic unmute --json | wj 'd["data"]["microphone"]')" = on ] && \
        [ "$(osyr audio mic off --json | wj 'd["data"]["muted"]')" = True ] && pass audio-mic-unmute || \
        fail audio-mic-unmute "$(osyr audio status 2>&1 | tr '\n' ' ')"
    [ "$(osyr audio mute --mic off --json | wj 'd["data"]["microphone"]')" = on ] && pass audio-mic-old-form || \
        fail audio-mic-old-form "$(osyr audio mic 2>&1 | tr '\n' ' ')"
fi
[ -x /opt/asr/bin/asr-server ] && ls /usr/share/osyr/models/stt/cohere-*.gguf /usr/share/osyr/models/stt/mmproj-*.gguf >/dev/null 2>&1 && \
    pass voice-installed || fail voice-installed "asr-server or the Cohere Transcribe model missing"
[ ! -e /opt/whisper ] && [ ! -e /usr/share/osyr/models/whisper ] && pass voice-no-whisper || fail voice-no-whisper "whisper left in the image"
# The image's real asr-server (its own ggml, not llama.cpp's) starts with the model: its version, then one second of
# silence read through OSYR's own path (the Catalan refusal and the reading are in the [talk] checks below)
out=$(env -i /opt/asr/bin/asr-server --version 2>&1); rc=$?
[ $rc -eq 0 ] && echo "$out" | grep -q "^version: 1.2" && pass voice-asr-runs || fail voice-asr-runs "rc=$rc $(echo "$out" | tail -n 2 | tr '\n' ' ')"
# A muted microphone (digital zeros) through OSYR's path gives nothing and is never sent to the model (it would
# invent a sentence); Catalan set with osyr audio voice language is refused through the same path, nothing read
python3 -c "import wave; w=wave.open('/tmp/s.wav','wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(bytes(96000))"
cp ~/.config/osyr/voice.json /tmp/voice.json.keep 2>/dev/null
timeout 600 python3 - > /tmp/asr-silence.out 2>&1 <<'PYEOF'
import sys
sys.path.insert(0, "/usr/lib/osyr")
from osyr import talk, voice, ptt
s = talk.Stt()
print("start", s.start(wait=300), s.why)
try:
    print("text", repr(s.transcribe(bytes(96000), "es")[0]), "silent", s.silent)
finally:
    s.stop()
print("transcribe", repr(voice.transcribe_("/tmp/s.wav", "es")[0]), ptt.LAST.get("stt"))
PYEOF
lang_out=$(osyr --json audio voice language ca 2>&1)
timeout 300 python3 - >> /tmp/asr-silence.out 2>&1 <<'PYEOF'
import sys
sys.path.insert(0, "/usr/lib/osyr")
from osyr import voice
try:
    voice.transcribe_("/tmp/s.wav"); print("ca not refused")
except voice.LanguageNotHeard as e:
    print("ca refused", e.lang)
PYEOF
if [ -f /tmp/voice.json.keep ]; then mv /tmp/voice.json.keep ~/.config/osyr/voice.json; else rm -f ~/.config/osyr/voice.json; fi
grep -q "^start True" /tmp/asr-silence.out && grep -q "^text '' silent 1" /tmp/asr-silence.out && \
    grep -q "^transcribe ''" /tmp/asr-silence.out && pass voice-asr-silence-nothing || \
    fail voice-asr-silence-nothing "$(tail -4 /tmp/asr-silence.out | tr '\n' ' ')"
echo "$lang_out" | grep -q '"listening": false' && grep -q "^ca refused ca" /tmp/asr-silence.out && pass voice-catalan-refused || \
    fail voice-catalan-refused "$(echo "$lang_out" | head -c 200) $(tail -1 /tmp/asr-silence.out)"
ls /lib/firmware/intel/sof/sof-icl.ri >/dev/null 2>&1 && ls /usr/share/alsa/ucm2 >/dev/null 2>&1 && pass audio-sof-ucm || fail audio-sof-ucm "SOF or UCM missing"

# --- [help] Help (Super+F1): the same as https://ccmai.org/osyr/help.html ---------------
osyr-help --plain 2>&1 | grep -q "Keyboard shortcuts" && grep -q 'mod+F1 exec.*osyr-help' /etc/sway/config && \
    pass help || fail help "$(osyr-help --plain 2>&1 | head -2)"

# --- [screen] Screen and diagnostics -----------------------------------------------------------
# The VM is slow: swayidle will have turned the screen off and grim would have nothing to copy
SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) swaymsg 'output * power on' >/dev/null
sleep 3  # until sway draws a frame, grim fails ("failed to copy output")
# The same from the command the agent uses
shot=$(osyr ui screenshot --json | wj 'd["data"].get("path", "")')
case "$shot" in "~/Pictures/Screenshots/osyr-"*.png) [ -s "$HOME/${shot#\~/}" ] && pass ui-screenshot || fail ui-screenshot "$shot is empty" ;;
    *) fail ui-screenshot "$(osyr ui screenshot 2>&1)" ;; esac
f=$(osyr-screenshot) && [ -s "$f" ] && pass screenshot || fail screenshot "$f locked=$(pgrep -x swaylock >/dev/null && echo yes || echo no)"
# Print Screen's own form: the picture on the clipboard too
f=$(osyr-screenshot --clipboard) && [ -s "$f" ] && WAYLAND_DISPLAY=wayland-1 XDG_RUNTIME_DIR=/run/user/$(id -u) \
    wl-paste --list-types 2>/dev/null | grep -qx image/png && pass screenshot-clipboard || fail screenshot-clipboard "$f"
# Alt+Tab: the keys are bound and the session's service runs (the keys themselves are tried by hand)
grep -q '^bindsym --no-repeat Mod1+Tab nop osyr-alttab next' /etc/sway/config && pgrep -x osyr-switcher >/dev/null && \
    pass alttab-service || fail alttab-service "osyr-switcher is not running"
grep -q '^bindsym \$mod+Shift+s exec osyr-screenshot --area' /etc/sway/config && pass screenshot-area-key || \
    fail screenshot-area-key "no binding"
# Without a terminal to ask, screenshots and conversations are not included;
# with --screenshots / --chats, they are
chatf=$HOME/.local/share/osyr/chats/20991231-235959.json
# (saved as the chat saves them: the folder and the file for the person alone)
mkdir -p "${chatf%/*}" && chmod 700 "${chatf%/*}"; (umask 077; echo '[{"role":"user","content":"vmcheck"}]' > "$chatf")
osyr-diag --local --quick > /tmp/diag0.out 2>&1
t0=$(sed -n 's/.*saved \(\/tmp\/[^ ]*\.tar\.gz\).*/\1/p' /tmp/diag0.out)
[ -n "$t0" ] && ! gzip -dc "$t0" | tar -tf - | grep -q 'screenshots/' && pass diag-no-screenshots-by-default || \
    fail diag-no-screenshots-by-default "$(tail -2 /tmp/diag0.out)"
[ -n "$t0" ] && ! gzip -dc "$t0" | tar -tf - | grep -q 'chats/' && pass diag-no-chats-by-default || \
    fail diag-no-chats-by-default "$(tail -2 /tmp/diag0.out)"
sleep 1
osyr-diag --local --quick --no-screenshots --chats > /tmp/diagc.out 2>&1
tc=$(sed -n 's/.*saved \(\/tmp\/[^ ]*\.tar\.gz\).*/\1/p' /tmp/diagc.out)
[ -n "$tc" ] && gzip -dc "$tc" | tar -tf - | grep -q 'chats/20991231-235959.json' && pass diag-chats || \
    fail diag-chats "$(tail -2 /tmp/diagc.out)"
rm -f "$chatf"
sleep 1  # another bundle name (it includes the time with seconds)
osyr-diag --local --screenshots > /tmp/diag.out 2>&1
t=$(sed -n 's/.*saved \(\/tmp\/[^ ]*\.tar\.gz\).*/\1/p' /tmp/diag.out)
[ -n "$t" ] && gzip -dc "$t" | tar -tf - | grep -q 'screenshots/osyr-' && pass diag-screenshots || fail diag-screenshots "$(tail -2 /tmp/diag.out)"
gzip -dc "$t" | tar -tf - | grep -q 'audio.txt' && pass diag-audio || fail diag-audio "no audio.txt"

# --- [names] OSYR's programs by their own names, never python3 -----------------------------------
# osyr/procname.py (1 Dec 2026): `pkill python3`, meant for a script of the user's, must not end
# the chat, the bar or OSYR's services. A chat started here (its greeting takes seconds), the
# bar and the disk watcher of the session, and no python3 process that is one of OSYR's
osyr-chat </dev/null >/dev/null 2>&1 & c=$!
for i in 1 2 3 4 5 6 7 8 9 10; do pgrep -x osyr-chat | grep -qx "$c" && break; sleep 1; done
pgrep -x osyr-chat | grep -qx "$c" && pass name-chat || fail name-chat "comm=$(cat /proc/$c/comm 2>/dev/null) $(pgrep -ax osyr-chat | tr '\n' ' ')"
# (the kernel gives the process the name of its file at once; the command line is the program's
# own doing, a moment later)
for i in 1 2 3 4 5 6 7 8 9 10; do tr '\0' ' ' < /proc/$c/cmdline 2>/dev/null | grep -q '^/usr/bin/osyr-chat' && break; sleep 1; done
tr '\0' ' ' < /proc/$c/cmdline 2>/dev/null | grep -q '^/usr/bin/osyr-chat' && pass name-chat-cmdline || \
    fail name-chat-cmdline "$(tr '\0' ' ' < /proc/$c/cmdline 2>/dev/null)"
# The bar's program outlives a burst of redraw requests (a volume key held down, a dictation): it used
# to end with the second one that came while the first was answered, and the bar showed an error
sp=$(pgrep -x osyr-status | head -1)
if [ -n "$sp" ]; then
    i=0; while [ $i -lt 150 ]; do kill -USR1 "$sp" 2>/dev/null; i=$((i+1)); done
    sleep 2
    kill -0 "$sp" 2>/dev/null && pass bar-survives-redraws || fail bar-survives-redraws "osyr-status ended"
else
    fail bar-survives-redraws "no osyr-status running"
fi
for p in osyr-status osyr-diskwatch; do
    pgrep -x $p >/dev/null && pass "name-$p" || fail "name-$p" "$(pgrep -af $p | head -2 | tr '\n' ' ')"
done
py=$(pgrep -ax python3 | grep osyr)
[ -z "$py" ] && pass name-no-osyr-python3 || fail name-no-osyr-python3 "$(echo "$py" | head -3 | tr '\n' ' ')"
kill $c 2>/dev/null; wait $c 2>/dev/null

# --- [desktop] Desktop: lock, notifications, displays -------------------------------------------
# (the serial console's login has no SWAYSOCK: swaymsg needs it, as in [a11y])
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
for p in swayidle mako; do pgrep -x $p >/dev/null && pass "desktop-$p" || fail "desktop-$p" "not running"; done
# The config loads without an error: a reload says so when a line is invalid ("Error(s) loading config!" in
# sway's log on every start before 9 Dec 2026: 'tray_output none' in 60-osyr-screenrec.conf)
# Without KVM a reload can take longer than swaymsg waits for its answer (3 s: "Unable to receive IPC response"):
# then sway's own check of the same files (sway -C, nothing started) says whether they load
sr=$(swaymsg -r reload 2>&1)
case $sr in *"Unable to receive IPC response"*) sr=$(sway -C -c /etc/sway/config 2>&1) && sr='{"success": true}' ;; esac
echo "$sr" | grep -q '"success": *true' && ! echo "$sr" | grep -qi 'error' \
    && pass desktop-sway-config-ok || fail desktop-sway-config-ok "$(echo "$sr" | tr '\n' ' ' | cut -c1-300)"
command -v swaylock >/dev/null && pass desktop-swaylock || fail desktop-swaylock "missing"
# swaylock checks the password with PAM as osyr, that is, with unix_chkpwd:
# without setuid it rejected all of them and the lock could not be removed
printf '%s\0' "$PW" | /usr/sbin/unix_chkpwd osyr nonull && pass lock-password-ok || \
    fail lock-password-ok "$(ls -l /usr/sbin/unix_chkpwd)"
printf '%s\0' "not-$PW" | /usr/sbin/unix_chkpwd osyr nonull 2>/dev/null && \
    fail lock-password-wrong "accepted a wrong password" || pass lock-password-wrong
python3 -c "import sys; sys.path.insert(0,'/usr/lib/osyr'); from osyr import notify; sys.exit(0 if notify.send('OSYR test', 'notification') else 1)" \
    && pass notify-send || fail notify-send "mako did not take it"
n=$(osyr ui display list --json | python3 -c 'import json,sys; print(len(json.loads(sys.stdin.read().strip().splitlines()[-1])["data"]["displays"]))')
[ "${n:-0}" -ge 1 ] && pass display-list || fail display-list "no displays"
# 'mode' with the resolution first, and without a name: the only display, or the only external one
dl=$(osyr ui display list --json)
d0=$(echo "$dl" | wj 'd["data"]["displays"][0]["name"] + " " + d["data"]["displays"][0]["mode"].split("@")[0]')
[ "$(osyr ui display mode "${d0#* }" "${d0%% *}" --json | jcode)" = OK ] && pass display-mode-res-first || \
    fail display-mode-res-first "$(osyr ui display mode "${d0#* }" "${d0%% *}" 2>&1 | tr '\n' ' ')"
one=$(echo "$dl" | wj '(lambda ds, ex: (ds if len(ds) == 1 else ex if len(ex) == 1 else [{"mode": "-"}])[0]["mode"].split("@")[0])(d["data"]["displays"], [o for o in d["data"]["displays"] if not o["internal"]])')
[ "$one" = - ] && res=1920x1080 || res=$one
r=$(osyr ui display mode "$res" --json | jcode)
{ [ "$one" != - ] && [ "$r" = OK ]; } || { [ "$one" = - ] && [ "$r" = UI_NO_DISPLAY ]; } && pass display-mode-no-name || \
    fail display-mode-no-name "one=$one code=$r"
if [ "${n:-0}" -ge 2 ]; then
    check display-extend osyr ui display extend right
    osyr ui display list --json | grep -q '"position": \[[1-9]' && pass display-extended || fail display-extended "second display not placed to the right"
    check display-mirror osyr ui display mirror
    sleep 3; pgrep -x wl-mirror >/dev/null && pass display-mirror-running || fail display-mirror-running "wl-mirror not running"
    check display-unmirror osyr ui display extend
    second=$(osyr ui display list --json | python3 -c 'import json,sys; print(json.loads(sys.stdin.read().strip().splitlines()[-1])["data"]["displays"][1]["name"])')
    check display-off osyr ui display off "$second"
    first=$(osyr ui display list --json | python3 -c 'import json,sys; print(json.loads(sys.stdin.read().strip().splitlines()[-1])["data"]["displays"][0]["name"])')
    [ "$(osyr ui display off "$first" --json | jcode)" = UI_LAST_DISPLAY ] && pass display-keeps-last || fail display-keeps-last "turned off the last display"
    check display-on osyr ui display on "$second"
    ls ~/.config/sway/config.d/50-osyr-displays.conf >/dev/null && pass display-remembered || fail display-remembered "no config saved"
fi

# --- [bluetooth] Bluetooth (the VM has no adapter: it must say so, not fail) -----------------------
{ [ "$(systemctl is-active bluetooth)" = active ] || [ ! -d /sys/class/bluetooth ]; } && pass bt-service || fail bt-service "$(systemctl is-active bluetooth)"
c=$(osyr bt status --json | jcode); { [ "$c" = OK ] || [ "$c" = BT_NO_ADAPTER ]; } && pass bt-status || fail bt-status "$c"

# --- [selftest] Hardware self-test ----------------------------------------------------------------
osyr sys selftest --json > /tmp/selftest.json 2>&1
python3 - <<'PY' && pass selftest-runs || fail selftest-runs "$(tail -c 200 /tmp/selftest.json)"
import json
r = json.loads(open("/tmp/selftest.json").read().strip().splitlines()[-1])
names = {t["test"] for t in r["data"]["results"]}
assert {"cpu", "gpu", "sound", "wifi", "bluetooth", "voice", "model"} <= names, names
PY
# no locale program in the image: tested with glibc directly
python3 -c 'import locale; locale.setlocale(locale.LC_ALL, "fr_FR.UTF-8")' 2>/dev/null && pass locales || fail locales "fr_FR missing"

# The local provider says which model is loaded, not the name used in requests ("local")
# (and it answers: through the guard since v0.60, which once refused the question, so "not answering" passed here)
wake_model
m=$(osyr ai status --json | wj 'd["data"]["model"] if d["ok"] else "not-answering " + d["code"] + " " + str(d["data"].get("error"))')
[ -n "$m" ] && [ "$m" != local ] && [ "${m%% *}" != not-answering ] && pass ai-status-local-model || fail ai-status-local-model "$m"

# Where the model should run: the choices, one of them recommended. Without --measure:
# the model in a VM without KVM is too slow for it (the measurement has its native cases)
a=$(osyr ai advise --json | wj '"%s %s" % (len(d["data"]["options"]), d["data"]["recommended"])')
case "$a" in "3 local"|"3 server") pass ai-advise ;; *) fail ai-advise "$a" ;; esac

# Tokens used, from the chat log and the daily summary: the five windows, whatever they hold
u=$(osyr ai usage --json | wj '"%s %s" % (d["ok"], [w.get("days") or w["label"] for w in d["data"]["windows"]])')
[ "$u" = "True [1, 7, 30, 'This month', 'Last month']" ] && pass ai-usage || fail ai-usage "$u"

# --- [provider] External provider ------------------------------------------------------------------
[ -n "$MOCKPORT" ] && {
    check ai-add osyr ai add mock --url "http://$HOST:$MOCKPORT/v1" --api-key secret123 --key-header X-API-Key
    [ "$(osyr ai use mock --json | jcode)" = CONFIRM_REQUIRED ] && pass ai-use-needs-confirm || fail ai-use-needs-confirm "?"
    check ai-use osyr ai use mock --confirm send-mock
    check ai-status osyr ai status
    check ai-models osyr ai models mock
    check ai-use-model osyr ai use mock --model mock-35b
    # Pairing: interactive (with --json it warns), and its tools
    [ "$(osyr ai pair --json | jcode)" = AI_PAIR_INTERACTIVE ] && pass ai-pair-json || fail ai-pair-json "?"
    openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out /tmp/k.pem 2>/dev/null &&
        qrencode -t ANSIUTF8 https://ccmai.org >/dev/null && pass ai-pair-tools || fail ai-pair-tools "openssl or qrencode"
    osyr ai use local >/dev/null
    # With the local model in use, the only provider is the second model (the chat's ask_server)
    [ "$(osyr ai second --json | wj 'd["data"]["second"]')" = mock ] && pass ai-second || fail ai-second "$(osyr ai second 2>&1)"
    osyr ai second off >/dev/null
    [ "$(osyr ai second --json | wj 'd["data"]["second"]')" = None ] && pass ai-second-off || fail ai-second-off "$(osyr ai second 2>&1)"
    osyr ai remove mock >/dev/null
}

# --- [image-signer] Image update: a manifest signed by another key is rejected ----------------------
ssh-keygen -q -t ed25519 -N "" -f /tmp/badkey >/dev/null 2>&1
printf 'VERSION=v0.0.0\nCOMMIT=0000000\nIMAGE_SHA256=0\nIMAGE_SIZE=1\nROOT_OFFSET=0\nROOT_SIZE=1\nROOT_SHA256=0\n' > /tmp/bad.manifest
ssh-keygen -Y sign -f /tmp/badkey -n osyr-image /tmp/bad.manifest >/dev/null 2>&1
S python3 -c 'import sys; sys.path.insert(0, "/usr/lib/osyr"); from osyr import image
try:
    image.verify(open("/tmp/bad.manifest", "rb").read(), open("/tmp/bad.manifest.sig", "rb").read()); print("ACCEPTED")
except image.ImageError as e:
    print("REJECTED", e)' > /tmp/badsig.out 2>&1
grep -q '^REJECTED.*not signed by an OSYR release key' /tmp/badsig.out && pass image-bad-signature || fail image-bad-signature "$(tail -2 /tmp/badsig.out | tr '\n' ' ')"

# --- [update] Update via git ---------------------------------------------------------------------
[ -n "$GITPORT" ] && {
    printf "REPO=http://$HOST:$GITPORT/osyr.git\nBRANCH=main\nCHANNEL=release\n" > /tmp/u.conf
    S cp /tmp/u.conf /etc/osyr/update.conf
    # Outside a test system the address is https and nothing else
    if [ ! -e /etc/osyr/testing ]; then
        [ "$(S osyr update code check --json | jcode)" = UPDATE_FETCH_FAILED ] && pass update-address-https-only || \
            fail update-address-https-only "an http address was taken"
        S touch /etc/osyr/testing
    fi
    code=$(S osyr update code check --json | jcode)
    { [ "$code" = UPDATE_NO_RELEASE ] || [ "$code" = UPDATE_AVAILABLE ] || [ "$code" = UPDATE_NONE ]; } && pass update-release-channel || fail update-release-channel "$code"
    sed -i 's/CHANNEL=release/CHANNEL=main/' /tmp/u.conf; S cp /tmp/u.conf /etc/osyr/update.conf
    [ "$(S osyr update code check --json | jcode)" = UPDATE_AVAILABLE ] && pass update-check || fail update-check "no update"
    # Daily notice: notifies once per version (the second time, nothing)
    n1=$(S osyr update code notify --json | python3 -c 'import json,sys; print(json.loads(sys.stdin.read().strip().splitlines()[-1])["data"].get("notified"))')
    n2=$(S osyr update code notify --json | python3 -c 'import json,sys; print(json.loads(sys.stdin.read().strip().splitlines()[-1])["data"].get("notified"))')
    [ "$n1" = True ] && [ "$n2" = None ] && pass update-notify-once || fail update-notify-once "first=$n1 second=$n2"
    [ "$(systemctl is-enabled osyr-update-check.timer)" = enabled ] && pass update-timer || fail update-timer "$(systemctl is-enabled osyr-update-check.timer)"
    # The hardened unit (ProtectSystem, no devices...) does the whole check
    # Like a fresh install: without /var/lib/osyr and /run/osyr-update (the checks
    # above create them; on the HP 15-ba the unit failed with 226/NAMESPACE)
    S mv /var/lib/osyr /var/lib/osyr.vmcheck; S rm -rf /run/osyr-update
    S systemctl start osyr-update-check.service >/dev/null 2>&1
    [ "$(systemctl show -p Result --value osyr-update-check.service)" = success ] && pass update-check-service || \
        fail update-check-service "$(S journalctl -u osyr-update-check --no-pager -n 3 | tr '\n' ' ')"
    S rm -rf /var/lib/osyr; S mv /var/lib/osyr.vmcheck /var/lib/osyr
    tok=$(S osyr update code apply --json | python3 -c 'import json,sys; print(json.loads(sys.stdin.read().strip().splitlines()[-1]).get("confirm"))')
    S rm -f /run/osyr/reboot-needed
    S osyr update code apply --confirm "$tok" > /tmp/upd-apply.out 2>&1 && [ "$(osyr-test-update 2>/dev/null)" = "update OK" ] && pass update-apply || fail update-apply "?"
    # No reboot: a new command needs nothing (not even the reboot flag)
    grep -q "Nothing to restart" /tmp/upd-apply.out && [ ! -e /run/osyr/reboot-needed ] && [ -r /run/osyr/session-reload ] && \
        pass update-no-reboot || fail update-no-reboot "$(tail -3 /tmp/upd-apply.out | tr '\n' ' ')"
    S osyr update code rollback >/dev/null && ! command -v osyr-test-update >/dev/null && pass update-rollback || fail update-rollback "?"
}
# --- M5 begin ---
# --- M5 end ---

# --- [clipboard] Clipboard and dictation (wl-clipboard, wtype) ----------------------------------------
export WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
printf 'copied text ñ' | wl-copy && [ "$(wl-paste --no-newline)" = "copied text ñ" ] && pass clipboard || fail clipboard "$(wl-paste 2>&1 | head -1)"
# Only presses and releases Shift: types nothing into the chat window
wtype -M shift -m shift && pass dictate-wtype || fail dictate-wtype "virtual keyboard refused"

# --- [a11y] Accessibility (osyr a11y, 8 Dec): foot hands its text on the reader's key, zoom, contrast ------------
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
# foot 1.26 takes the options osyr-term adds (otherwise osyr-term leaves them out)
foot -C -c /etc/xdg/foot/foot.ini -o initial-color-theme=light -o "font=JetBrains Mono:size=14,DejaVu Sans Mono:size=14" >/dev/null 2>&1 \
    && pass a11y-foot-options || fail a11y-foot-options "$(foot -C -c /etc/xdg/foot/foot.ini -o initial-color-theme=light 2>&1 | head -2)"
# (its shell outlives the section, ended at its end: foot closes when its shell ends, and on 16 Dec 2026 the section took
# 152 s without KVM, so the old `sleep 120` ended this foot before a11y-foot-signal looked, which said "died on SIGUSR2")
foot -c /etc/xdg/foot/foot.ini --app-id osyr-a11y-test sh -c 'echo "a11y visible check 4521"; sleep 1800' >/dev/null 2>&1 &
A11Y_FOOT=$! A11Y_FOOT_T0=$(date +%s)
sleep 4
con=$(swaymsg -t get_tree | python3 -c 'import json,sys
def walk(n):
    if n.get("app_id") == "osyr-a11y-test": print(n["id"])
    for c in n.get("nodes", []) + n.get("floating_nodes", []): walk(c)
walk(json.load(sys.stdin))' | head -1)
swaymsg "[con_id=${con:-0}] focus" >/dev/null 2>&1
# (osyr-a11y-take keeps the text only for a reading that waits for it: the nonce in a11y-want names the file)
rd=/run/user/$(id -u)/osyr; nonce=$(head -c 8 /dev/urandom | od -An -tx1 | tr -d ' \n')
rm -f "$rd"/a11y-take.*; (umask 077; printf %s "$nonce" > "$rd/a11y-want")
wtype -k XF86Launch9; for i in 1 2 3 4 5 6 7 8 9 10; do [ -e "$rd/a11y-take.$nonce" ] && break; sleep 1; done
grep -q "a11y visible check 4521" "$rd/a11y-take.$nonce" 2>/dev/null && pass a11y-pipe-visible || \
    fail a11y-pipe-visible "foot handed nothing on XF86Launch9: $(ls -l "$rd"/ 2>&1 | tr '\n' ' ')"
rm -f "$rd/a11y-want" "$rd"/a11y-take.*
swaymsg "[con_id=${con:-0}] focus" >/dev/null 2>&1
r=$(osyr a11y read --json)
[ "$(echo "$r" | wj 'd["code"] + " " + d["data"].get("source", "")')" = "OK terminal" ] && ! echo "$r" | grep -q 4521 \
    && pass a11y-read || fail a11y-read "$r"
osyr a11y stop >/dev/null
tail -3 ~/.local/state/osyr/tools.log | grep -q 4521 && fail a11y-trace "the text reached tools.log" || pass a11y-trace
# (swaymsg -r prints its JSON on several lines: read whole, not wj's last line)
scale() { swaymsg -r -t get_outputs | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["scale"])'; }
s0=$(scale)
osyr a11y zoom 1.5 >/dev/null; s1=$(scale)
osyr a11y zoom reset >/dev/null; s2=$(scale)
python3 -c "import sys; a, b, c = map(float, sys.argv[1:]); sys.exit(0 if abs(b - 1.5 * a) < 0.01 and abs(c - a) < 0.01 else 1)" \
    "$s0" "$s1" "$s2" && pass a11y-zoom || fail a11y-zoom "$s0 -> $s1 -> $s2"
kill -0 "$A11Y_FOOT" 2>/dev/null && a11y_foot_before=alive || a11y_foot_before=gone
check a11y-contrast-on osyr a11y contrast on
sleep 2
bars=$(swaymsg -r -t get_bar_config | tr -d '[]" \n')
# (osyr-rec: the screen recorder's own bar, 60-osyr-screenrec.conf, 9 Dec 2026: each bar once, none added)
{ [ "$bars" = osyr ] || [ "$bars" = osyr,osyr-rec ]; } && swaymsg -t get_version >/dev/null && pass a11y-contrast-reload || fail a11y-contrast-reload "bars: $bars"
# (the foot this section started, by its PID: alive before the contrast's SIGUSR2 and still alive after it)
if [ "$a11y_foot_before" = alive ] && kill -0 "$A11Y_FOOT" 2>/dev/null; then pass a11y-foot-signal
elif [ "$a11y_foot_before" = alive ]; then fail a11y-foot-signal "foot died on SIGUSR2 (it was alive just before; $(($(date +%s) - A11Y_FOOT_T0)) s old)"
else fail a11y-foot-signal "the test's foot had already ended before the contrast was switched on ($(($(date +%s) - A11Y_FOOT_T0)) s old)"; fi
check a11y-contrast-off osyr a11y contrast off
[ ! -e ~/.config/sway/config.d/40-osyr-a11y.conf ] && pass a11y-file-gone || fail a11y-file-gone "still there"
kill "$A11Y_FOOT" 2>/dev/null; rm -f ~/.config/osyr/a11y.json; swaymsg workspace number 1 >/dev/null

# --- [screen-layout] The layout of the screens OSYR remembers (osyr screen layout; docs/ARCHITECTURE.md) --------
# The VM has ONE virtual output, so what is checked is the part that needs the real sway: its JSON (get_outputs,
# get_workspaces), the service the session starts, the state file, the apply. Two screens, a plug and an unplug, and a
# workspace moved between screens are in tests/screenlayout_cases.py (a pretend sway): `swaymsg create_output` exists
# only for the headless and wayland backends, not for this session's.
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
sl_out=$(swaymsg -r -t get_outputs | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["name"])')
sl_scale=$(swaymsg -r -t get_outputs | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["scale"])')
pgrep -u "$(id -u)" -f 'screen layout watch' >/dev/null && pass screenlayout-service || fail screenlayout-service "the session's watcher is not running"
# The watcher is paused (SIGSTOP; its own pids, found by pgrep) while the checks change things by hand: else it would
# save a half-way state (the scale put back to 1 before `apply` runs) and the checks would race it.
sl_pids=$(pgrep -u "$(id -u)" -f 'screen layout watch' | tr '\n' ' ')
[ -n "$sl_pids" ] && kill -STOP $sl_pids 2>/dev/null
sl_scale_is() {   # wait up to 3 s for sway to show scale $1 (it carries a command out a few ms after it answers)
    local i
    for i in $(seq 1 30); do
        swaymsg -r -t get_outputs | python3 -c 'import json,sys; sys.exit(0 if abs(json.load(sys.stdin)[0]["scale"] - float(sys.argv[1])) < 0.001 else 1)' "$1" && return 0
        sleep 0.1
    done
    return 1
}
osyr screen layout forget >/dev/null
[ "$(osyr --json screen layout | wj 'd["data"]["remembered"]')" = False ] && pass screenlayout-none || fail screenlayout-none "$(osyr --json screen layout)"
osyr ui display scale "$sl_out" 1.25 >/dev/null
f=$HOME/.config/osyr/screen-layouts.json
for i in $(seq 1 30); do grep -q '"scale": 1.25' "$f" 2>/dev/null && break; sleep 0.1; done
[ "$(stat -c %a "$f" 2>/dev/null)" = 600 ] && [ "$(python3 -c 'import json,sys; print(list(json.load(open(sys.argv[1]))["sets"][0]["screens"].values())[0]["scale"])' "$f" 2>/dev/null)" = 1.25 ] \
    && pass screenlayout-saved || fail screenlayout-saved "$(ls -l "$f" 2>&1) $(head -c 300 "$f" 2>/dev/null | tr '\n' ' ')"
swaymsg "output $sl_out scale 1" >/dev/null
sl_scale_is 1 >/dev/null
osyr screen layout apply >/dev/null
sl_scale_is 1.25 && pass screenlayout-applied || fail screenlayout-applied "scale is not 1.25: $(swaymsg -r -t get_outputs | head -c 200)"
[ "$(osyr --json screen layout | wj 'd["data"]["remembered"]')" = True ] && pass screenlayout-show || fail screenlayout-show "$(osyr --json screen layout)"
osyr screen layout forget >/dev/null
[ "$(osyr --json screen layout | wj 'd["data"]["remembered"]')" = False ] && pass screenlayout-forget || fail screenlayout-forget "$(osyr --json screen layout)"
osyr ui display scale "$sl_out" "$sl_scale" >/dev/null
[ -n "$sl_pids" ] && kill -CONT $sl_pids 2>/dev/null
sleep 4; osyr screen layout forget >/dev/null    # (the watcher saved the scale put back: nothing is left of this check)

# --- [look] The look (osyr ui theme / accent, 10 Dec; docs/LOOK-PLAN.md): Inter, foot's options, the bar ------------
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
[ "$(fc-match Inter family)" = "Inter Variable" ] && pass look-inter-font || fail look-inter-font "$(fc-match Inter)"
# The terminals' font (JetBrains Mono, package/jetbrains-mono-font), then DejaVu Sans Mono for what it lacks (☐ U+2610),
# then the colour emoji
fb=$(fc-match -s "JetBrains Mono" family | awk '!s[$0]++' | head -3 | tr '\n' '|')
[ "$fb" = "JetBrains Mono|DejaVu Sans Mono|Noto Color Emoji|" ] && pass look-mono-font || fail look-mono-font "$fb"
fc-list ':charset=2610' family | grep -q 'DejaVu Sans Mono' && pass look-mono-fallback-glyphs || fail look-mono-fallback-glyphs "$(fc-list ':charset=2610' family | head -3)"
# foot takes every option of every look (osyr-term would leave them out, and the look with them)
bad=""
for t in light classic dark; do for a in blue orange; do
    python3 -I -c "import subprocess, sys; sys.path.insert(0, '/usr/lib/osyr'); from osyr import theme
sys.exit(subprocess.run(['foot', '-C', '-c', '/etc/xdg/foot/foot.ini', *theme.foot_overrides({'theme': '$t', 'accent': '$a'})],
capture_output=True).returncode)" || bad="$bad $t/$a"
done; done
[ -z "$bad" ] && pass look-foot-options || fail look-foot-options "refused:$bad"
osyr ui theme light >/dev/null && sleep 3 && swaymsg -t get_bar_config osyr | grep -q '"position": "top"' \
    && [ -f ~/.config/sway/config.d/30-osyr-theme.conf ] && pass look-theme-light || fail look-theme-light "$(osyr ui theme 2>&1)"
osyr ui theme classic >/dev/null && sleep 3 && swaymsg -t get_bar_config osyr | grep -q '"position": "bottom"' \
    && pass look-theme-classic || fail look-theme-classic "$(swaymsg -t get_bar_config osyr | head -5 | tr '\n' ' ')"
osyr ui theme dark >/dev/null && sleep 3 && [ ! -f ~/.config/sway/config.d/30-osyr-theme.conf ] \
    && pgrep -x -u "$(id -u)" osyr-status >/dev/null && pass look-theme-back-and-bar || fail look-theme-back-and-bar "$(osyr ui theme 2>&1)"
tail -5 ~/.local/state/osyr/tools.log | grep -q '"tool": "ui theme"' && pass look-traced || fail look-traced "$(tail -2 ~/.local/state/osyr/tools.log)"

# --- [drive] osyr app type / app key: the keyboard of a real window (4 Dec) -----------------------
# No program of the image takes typed text outside a terminal, and osyr app type refuses terminals on
# purpose, so the real window is a foot that saves what it receives with cat. What this proves: the window
# is focused and checked, wtype's unicode arrives right (accents, ñ, ¿, quotes, a newline), Ctrl+D (a key
# combination of drive.py) reaches the window. The 10 ms between characters is unmeasured: if characters
# are lost here, raise drive.DELAY_MS.
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
rm -f /tmp/drive-typed.txt
foot --app-id osyr-drive-test sh -c 'cat > /tmp/drive-typed.txt' >/dev/null 2>&1 &
sleep 4
con=$(swaymsg -t get_tree | python3 -c 'import json,sys
def walk(n):
    if n.get("app_id") == "osyr-drive-test": print(n["id"])
    for c in n.get("nodes", []) + n.get("floating_nodes", []): walk(c)
walk(json.load(sys.stdin))' | head -1)
printf 'Había una vez, en España, un niño: "¿Dónde está la niña?" Ñandú\n' > /tmp/drive-expected.txt
r=$(PYTHONPATH=/usr/lib/osyr python3 -c '
import sys
from osyr import drive
con = int(sys.argv[1])
print(drive.focus(con) and drive.focused_id() == con, end=" ")
print(drive.wtype(["-d", str(drive.DELAY_MS), "--", open("/tmp/drive-expected.txt").read()]), end=" ")
print(drive.wtype(drive.keys_args(["ctrl+d"])))' "${con:-0}" 2>&1)
sleep 2
[ "$r" = "True None None" ] && cmp -s /tmp/drive-typed.txt /tmp/drive-expected.txt && pass drive-type-real-window \
    || fail drive-type-real-window "$r | typed: $(cat /tmp/drive-typed.txt 2>&1 | head -c 200)"
pkill -f osyr-drive-test; swaymsg workspace number 1 >/dev/null
r=$(osyr app type foot hello --json | jcode); [ "$r" = APP_NOT_FOUND ] && pass drive-never-the-terminal || fail drive-never-the-terminal "$r"

# --- [falken] Falken applications: the notes and their window (4 Dec) -----------------------------
# The Notes application through the osyr command, as the agent uses it, and its view in a real window:
# it opens, it shows the note that was asked for, the keyboard stays where it was (the user goes on
# talking to the chat) and hide closes it. The notes go to /tmp, like all test data.
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
export NOTES_DIR=/tmp/falken-notes FALKEN_AUDIT=/tmp/falken-audit.jsonl
rm -rf /tmp/falken-notes
views() { swaymsg -t get_tree | python3 -c 'import json,sys
def walk(n):
    if n.get("app_id") == "falken-view": print(n["id"], n.get("focused"))
    for c in n.get("nodes", []) + n.get("floating_nodes", []): walk(c)
walk(json.load(sys.stdin))'; }
r=$(osyr notes create "VM test" --text "- one" --json | jcode)
[ "$r" = OK ] && [ "$(cat /tmp/falken-notes/vm-test.md 2>/dev/null | tr '\n' '|')" = "# VM test||- one|" ] && pass falken-notes-create \
    || fail falken-notes-create "$r $(cat /tmp/falken-notes/vm-test.md 2>&1 | head -c 120)"
r=$(osyr notes add vm test --text two --json | jcode)
[ "$r" = OK ] && grep -qx -- "- two" /tmp/falken-notes/vm-test.md && pass falken-notes-add || fail falken-notes-add "$r"
r=$(osyr notes show vm test --json | jcode); sleep 2; v=$(views)
[ "$r" = OK ] && [ -n "$v" ] && [ "$(echo "$v" | wc -l)" = 1 ] && pass falken-view-opens || fail falken-view-opens "$r | $v"
echo "$v" | grep -q " False$" && pass falken-view-leaves-the-keyboard || fail falken-view-leaves-the-keyboard "$v"
f=$(PYTHONPATH=/usr/lib/falken python3 -m falken.view notes --once --plain --width 60 --height 12 2>&1)
echo "$f" | grep -q "VM test" && echo "$f" | grep -q "2 .*two" && pass falken-view-draws-the-note || fail falken-view-draws-the-note "$(echo "$f" | head -6 | tr '\n' '|')"
r=$(osyr notes undo --json | jcode)
[ "$r" = OK ] && ! grep -q two /tmp/falken-notes/vm-test.md && pass falken-notes-undo || fail falken-notes-undo "$r"
r=$(osyr notes delete vm test --json | jcode)
[ "$r" = CONFIRM_REQUIRED ] && [ -f /tmp/falken-notes/vm-test.md ] && pass falken-delete-asks || fail falken-delete-asks "$r"
r=$(osyr notes hide --json | jcode); sleep 2
[ "$r" = OK ] && [ -z "$(views)" ] && pass falken-view-closes || fail falken-view-closes "$r | $(views)"
unset NOTES_DIR FALKEN_AUDIT

# --- Music and Photos: the two applications on the real sound server and the picture code (7 Dec) ---
# Music plays a generated tone through ffmpeg to the session's PipeWire (pulse): the check looks at the sound
# server itself (a "Falken" stream) and at the player's process, then pauses and stops it. Photos is given a
# small generated picture: find, the window of show, and the sixel the window would send to foot.
export MUSIC_DIR=/tmp/falken-music MUSIC_MEDIA=/tmp/falken-music-media MUSIC_STATE=/tmp/falken-music-state MUSIC_VOLUME_CMD=none
export FALKEN_AUDIT=/tmp/falken-audit.jsonl
rm -rf "$MUSIC_DIR" "$MUSIC_STATE" "$MUSIC_MEDIA"; mkdir -p "$MUSIC_DIR/Vmtone/Sine" "$MUSIC_MEDIA"
ffmpeg -nostdin -v error -f lavfi -i "sine=frequency=440:duration=60" "$MUSIC_DIR/Vmtone/Sine/01 Sine.ogg" 2>/tmp/falken-music-gen.err
r=$(osyr music find vmtone --json | jcode)
[ "$r" = OK ] && osyr music find vmtone --json | grep -qi "sine" && pass falken-music-find || fail falken-music-find "$r $(head -c 150 /tmp/falken-music-gen.err)"
sink_streams() { pactl list sink-inputs 2>/dev/null | grep -c 'application.name = "Falken"\|media.name = "Music"'; }
r=$(osyr music play vmtone --json | jcode); sleep 4
pid=$(python3 -c 'import json; print(json.load(open("/tmp/falken-music-state/status.json"))["pid"])' 2>/dev/null)
[ "$r" = OK ] && [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && pgrep -f 'ffmpeg.*-f pulse.*Falken' >/dev/null && pass falken-music-player-runs || \
    fail falken-music-player-runs "$r pid=$pid ffmpeg=$(pgrep -fa 'ffmpeg' | head -c 200) $(cat /tmp/falken-music-state/status.json 2>&1 | head -c 200)"
[ "$(sink_streams)" -ge 1 ] && pass falken-music-plays || fail falken-music-plays "$(pactl list sink-inputs 2>&1 | head -c 300 | tr '\n' ' ')"
r=$(osyr music control pause --json | jcode); sleep 1
st=$(ps -o stat= -p "$(pgrep -f 'ffmpeg.*-f pulse.*Falken' | head -1)" 2>/dev/null | tr -d ' ')
[ "$r" = OK ] && grep -q '"paused": *true' /tmp/falken-music-state/status.json && [ "${st:0:1}" = T ] && pass falken-music-pause || fail falken-music-pause "$r state=$st"
r=$(osyr music control resume --json | jcode); sleep 1
st=$(ps -o stat= -p "$(pgrep -f 'ffmpeg.*-f pulse.*Falken' | head -1)" 2>/dev/null | tr -d ' ')
[ "$r" = OK ] && [ -n "$st" ] && [ "${st:0:1}" != T ] && pass falken-music-resume || fail falken-music-resume "$r state=$st"
r=$(osyr music control stop --json | jcode); sleep 3
! kill -0 "$pid" 2>/dev/null && ! pgrep -f 'ffmpeg.*-f pulse.*Falken' >/dev/null && [ ! -e /tmp/falken-music-state/status.json ] && [ "$(sink_streams)" = 0 ] && \
    pass falken-music-stops || fail falken-music-stops "$r player=$(kill -0 "$pid" 2>&1 && echo alive) ffmpeg=$(pgrep -fa 'ffmpeg.*pulse' | head -c 120) streams=$(sink_streams)"
pkill -f music_player.py 2>/dev/null; unset MUSIC_DIR MUSIC_MEDIA MUSIC_STATE MUSIC_VOLUME_CMD

export PHOTOS_DIR=/tmp/falken-pictures FALKEN_SIXEL=1 FALKEN_AUDIT=/tmp/falken-audit.jsonl
rm -rf "$PHOTOS_DIR"; mkdir -p "$PHOTOS_DIR/Vmbeach"
ffmpeg -nostdin -v error -f lavfi -i "testsrc=size=160x90:rate=1" -frames:v 1 "$PHOTOS_DIR/Vmbeach/IMG_0001.png" 2>/tmp/falken-photo-gen.err
r=$(osyr photos find vmbeach --json | jcode)
n=$(osyr photos find vmbeach --json | wj 'd["data"]["total"]' 2>/dev/null)
[ "$r" = OK ] && [ "$n" = 1 ] && pass falken-photos-find || fail falken-photos-find "$r total=$n $(head -c 150 /tmp/falken-photo-gen.err)"
r=$(osyr photos show vmbeach --json | jcode); sleep 2; v=$(views)
[ "$r" = OK ] && [ "$(echo "$v" | wc -l)" = 1 ] && [ -n "$v" ] && pass falken-photos-show-opens || fail falken-photos-show-opens "$r | $v"
# What the window sends to foot for the picture: a sixel (ESC P ... q, bands, ESC \)
sx=$(PYTHONPATH=/usr/lib/falken python3 -c '
import sys
from falken import picture
img = picture.load(sys.argv[1], 160, 90)
if not img: print("NOLOAD"); sys.exit(1)
w, h, px = img[:3]
s = picture.sixel(w, h, px, *img[3:])   # load gives (w, h, indices, palette) since v0.53.0, (w, h, rgb) before
sys.stdout.write(f"{w}x{h} {len(s)} " + ("INTRO" if s.startswith("\x1bP") and "q" in s[:12] else "BADINTRO") + (" END" if s.endswith("\x1b\\") else " NOEND") + (" DATA" if "#" in s else " NODATA"))' "$PHOTOS_DIR/Vmbeach/IMG_0001.png" 2>&1)
echo "$sx" | grep -q "^160x90 .* INTRO END DATA" && pass falken-photos-sixel || fail falken-photos-sixel "$sx"
r=$(osyr photos hide --json | jcode); sleep 2
[ -z "$(views)" ] && pass falken-photos-view-closes || fail falken-photos-view-closes "$r | $(views)"
unset PHOTOS_DIR FALKEN_SIXEL FALKEN_AUDIT

# --- [pair] Pairing a provider (osyr ai pair) end to end -------------------------------------------
# The "browser" encrypts the key with openssl, like WebCrypto (RSA-OAEP SHA-256)
[ -n "$PAIRPORT" ] && [ -n "$MOCKPORT" ] && {
cat > /tmp/pair-drive.py <<'PYEOF'
import base64, json, os, pty, re, select, subprocess, sys, time, urllib.request
host, pport, mport = sys.argv[1:4]
srv = f"http://{host}:{pport}/osyr-diag/pair"
pid, fd = pty.fork()
if pid == 0:
    os.execvp("osyr", ["osyr", "ai", "pair", "--server", srv])
out = b""
def wait(pat, t=120):
    global out
    end = time.time() + t
    while time.time() < end:
        # (never a blocking read: a pair that hangs silently must end in TIMEOUT, not hold the whole script)
        if select.select([fd], [], [], 1)[0]:
            try:
                d = os.read(fd, 4096)
            except OSError:
                d = b""
            if not d:
                break
            out += d
        m = re.search(pat, out)
        if m:
            return m
    print("TIMEOUT", pat, out.decode(errors="replace")[-300:]); sys.exit(1)
code = wait(rb"code\s+([A-Z0-9]{4}-[A-Z0-9]{4})").group(1).decode().replace("-", "")
pub = json.load(urllib.request.urlopen(f"{srv}/key?c={code}"))["pubkey"]
open("/tmp/pub.pem", "w").write(pub)
enc = subprocess.run(["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", "/tmp/pub.pem",
                      "-pkeyopt", "rsa_padding_mode:oaep", "-pkeyopt", "rsa_oaep_md:sha256",
                      "-pkeyopt", "rsa_mgf1_md:sha256"], input=b"secret123", capture_output=True, check=True).stdout
body = {"code": code, "key_enc": base64.b64encode(enc).decode(), "provider": {
    "name": "paired", "label": "Test server", "url": f"http://{host}:{mport}/v1", "key_header": "X-API-Key",
    "context": 4096}}  # the context sent by the page overrides the detected one
urllib.request.urlopen(urllib.request.Request(f"{srv}/submit", data=json.dumps(body).encode(),
                                              headers={"Content-Type": "application/json"}))
wait(rb"Name for this provider \[paired\][^\n]*: $"); os.write(fd, b"\n")   # (then what the name is for)
wait(rb"Use it now\? \[Y/n\] "); os.write(fd, b"y\n")
wait(rb"Continue\? \[y/N\] "); os.write(fd, b"y\n")
wait(rb'Using "paired"')
print("PAIRED")
PYEOF
r=$(python3 /tmp/pair-drive.py "$HOST" "$PAIRPORT" "$MOCKPORT" 2>&1)
echo "$r" | grep -q PAIRED && osyr ai list | grep "paired" | grep -q "context=4096" && pass ai-pair-flow || fail ai-pair-flow "$(echo "$r" | tail -2 | tr '\n' ' ')"
osyr ai use local >/dev/null; osyr ai remove paired >/dev/null
}

# --- [reminders] Reminders ---------------------------------------------------------------------------
R=$HOME/.local/share/osyr/reminders.json
st() { python3 -c "import json,sys; print([r.get('done') for r in json.load(open('$R')) if r['id']==sys.argv[1]][0])" "$1"; }
id1=$(osyr remind add 3s "test reminder" --json | python3 -c 'import json,sys; print(json.loads(sys.stdin.read().strip().splitlines()[-1])["data"].get("id"))')
id2=$(osyr remind add 1h "another" --json | python3 -c 'import json,sys; print(json.loads(sys.stdin.read().strip().splitlines()[-1])["data"].get("id"))')
sleep 10
[ "$(st "$id1")" = fired ] && pass remind-fires || fail remind-fires "state $(st "$id1"); $(systemctl --user status "osyr-remind-$id1" --no-pager 2>&1 | tail -3 | tr '\n' ' ')"
osyr remind list | grep -q "another" && pass remind-list || fail remind-list "?"
# The diag counts the reminders but does not include their text
osyr-diag --local --quick --no-screenshots > /tmp/diag2.out 2>&1
t2=$(sed -n 's/.*saved \(\/tmp\/[^ ]*\.tar\.gz\).*/\1/p' /tmp/diag2.out)
n=$(gzip -dc "$t2" | tar -tf - | grep 'reminders.txt$')
r=$(gzip -dc "$t2" | tar -xOf - "$n" 2>/dev/null)  # BusyBox's tar: no --wildcards
echo "$r" | grep -q "reminder(s)" && ! echo "$r" | grep -q "another" && pass diag-reminders-private || \
    fail diag-reminders-private "$(echo "$r" | tr '\n' ' ')"
osyr remind cancel "$id2" >/dev/null && [ "$(st "$id2")" = cancelled ] && ! systemctl --user -q is-active "osyr-remind-$id2.timer" && pass remind-cancel || fail remind-cancel "?"
[ "$(osyr remind add yesterday x --json | jcode)" = REMIND_BAD_TIME ] && pass remind-bad-time || fail remind-bad-time "?"
# Powered off when it was due: on entering the session it is reported as missed
python3 -c "import json; d=json.load(open('$R')); d.append({'id':'old001','when':'2020-01-01 00:00:00','text':'missed'}); json.dump(d, open('$R','w'))"
# (what finished more than a week ago is cleaned up in the same pass: check what it returns)
m=$(osyr remind restore --json | python3 -c 'import json,sys; print(json.loads(sys.stdin.read().strip().splitlines()[-1])["data"].get("missed"))')
[ "$m" = 1 ] && pass remind-restore || fail remind-restore "missed=$m"
# 22 Dec 2026: the agenda's reminders are not a 1-minute timer any more: one timer armed for the next due reminder (or
# the 12 h cap), re-armed by a path unit when the agenda changes
sleep 1
n=$(systemctl --user list-timers --all --no-legend 2>/dev/null | grep -c 'osyr-agenda-notices-')
[ "$n" = 1 ] && ! systemctl --user list-timers --all --no-legend 2>/dev/null | grep 'osyr-agenda-notices' | grep -q ' 1min ' && \
    pass agenda-timer-armed || fail agenda-timer-armed "timers=$n: $(systemctl --user list-timers --all --no-legend 2>&1 | grep agenda | tr '\n' ' ' | cut -c1-200)"
systemctl --user -q is-active osyr-agenda-watch.path && pass agenda-watch-path || fail agenda-watch-path "$(systemctl --user status osyr-agenda-watch.path --no-pager 2>&1 | tail -2 | tr '\n' ' ')"

# --- [cron] cron: the service runs, and a user's own crontab works without a password ------------
[ "$(systemctl is-active crond)" = active ] && [ "$(systemctl is-active cron)" = active ] && pass cron-service || \
    fail cron-service "crond is $(systemctl is-active crond), cron is $(systemctl is-active cron)"
sudo -k
rm -f /tmp/cron-ran
echo '* * * * * touch /tmp/cron-ran' | crontab - 2>/tmp/cron.err && [ "$(crontab -l 2>>/tmp/cron.err)" = '* * * * * touch /tmp/cron-ran' ] \
    && pass cron-own-table || fail cron-own-table "$(tr '\n' ' ' < /tmp/cron.err | cut -c1-200)"
# The helper takes nothing that names a user or a folder, and the table itself is root's to write
sudo -n /usr/lib/osyr/osyr-crontab -u root >/dev/null 2>&1; r1=$?
sudo -n /usr/lib/osyr/osyr-crontab -c /etc/sudoers.d - </dev/null >/dev/null 2>&1; r2=$?
( echo x >> /var/spool/cron/crontabs/osyr ) 2>/dev/null; r3=$?
[ "$r1" != 0 ] && [ "$r2" != 0 ] && [ "$r3" != 0 ] && [ ! -e /var/spool/cron/crontabs/root ] && pass cron-helper-narrow || \
    fail cron-helper-narrow "exits $r1 $r2 $r3; $(ls /var/spool/cron/crontabs | tr '\n' ' ')"
i=0; while [ ! -e /tmp/cron-ran ] && [ $i -lt 100 ]; do sleep 2; i=$((i + 1)); done
[ -e /tmp/cron-ran ] && [ "$(stat -c %U /tmp/cron-ran)" = "$ME" ] && pass cron-runs || \
    fail cron-runs "$(ls -l /tmp/cron-ran 2>&1); $(journalctl -u crond -b --no-pager | tail -3 | tr '\n' ' ')"
crontab -r 2>/dev/null; crontab -l >/dev/null 2>&1 && fail cron-remove "the table is still there" || pass cron-remove

# --- [disks] USB and external disks: mounted automatically (osyr-automount), osyr disk ---------
d=$(osyr disk list --json | wj '[x["path"] for x in d["data"]["disks"] if x["name"]=="OSYRTEST"][0]' 2>/dev/null)
[ "$d" = "/run/media/$ME/OSYRTEST" ] && pass disk-automount || fail disk-automount "$(osyr disk list 2>&1 | tail -2); $(systemctl status 'osyr-automount@*' --no-pager 2>&1 | tail -3 | tr '\n' ' ')"
osyr files list "$d" --json | wj 'd["data"]["entries"]' | grep -q hello.txt && pass disk-files || fail disk-files "?"
echo test > "$d/written.txt" && [ "$(stat -c %U "$d/written.txt")" = "$ME" ] && pass disk-writable || fail disk-writable "?"
# The drivers for what Windows disks use: ntfs3 (read-write; a volume Windows left dirty is refused for writing, so
# osyr-automount opens it read-only and says so, never forced), exfat and vfat. No mkfs.ntfs in the image: an NTFS
# volume itself is not made here (the dirty-volume path is in tests/disk_cases.py with a pretend mount).
for fsname in ntfs3 exfat vfat; do   # built in or a module that mount loads by itself (the fs-<name> alias)
    grep -qw "$fsname" /proc/filesystems || modinfo "$fsname" >/dev/null 2>&1 && pass "disk-driver-$fsname" || fail "disk-driver-$fsname" "no $fsname driver"
done
# Encrypted backup to the USB stick (docs/BACKUP-PLAN.md): in the background, everything (keys too), nothing readable
# on the stick; then one file brought back after deleting it (asked: the --confirm token of its own question)
mkdir -p ~/Documents && echo "bk OSYR-VM-MARK" > ~/Documents/bk-test.txt
echo "machine vmtest.invalid login x password OSYR-VM-MARK" > ~/.netrc
c=$(osyr backup now OSYRTEST --json | jcode)
for i in $(seq 300); do osyr backup status --json | grep -q '"running": null' && break; sleep 1; done
[ "$c" = OK ] && osyr backup status | grep -q "Last backup to OSYRTEST" && ! grep -rqa "OSYR-VM-MARK" "$d/OSYR-backup" && \
    osyr backup files OSYRTEST netrc --json | grep -q '"count": 1' && \
    pass backup-run || fail backup-run "code=$c $(osyr backup status 2>&1 | tail -2 | tr '\n' ' ')"
rm -f ~/Documents/bk-test.txt
t=$(osyr backup restore OSYRTEST --only Documents/bk-test.txt --json | python3 -c 'import json,sys; print(json.load(sys.stdin).get("confirm") or "")')
osyr backup restore OSYRTEST --only Documents/bk-test.txt --wait --confirm "$t" --json >/dev/null
grep -q OSYR-VM-MARK ~/Documents/bk-test.txt 2>/dev/null && pass backup-restore || fail backup-restore "token=$t"
rm -f ~/.netrc
# (sudo -k: a password typed a moment ago must not be what lets it through)
sudo -k
[ "$(osyr disk eject OSYRTEST --json | jcode)" = OK ] && ! grep -q "/run/media/$ME/OSYRTEST" /proc/mounts && pass disk-eject || \
    fail disk-eject "$(osyr disk eject OSYRTEST --json 2>&1 | tail -c 400 | tr '\n' ' '); $(grep OSYRTEST /proc/mounts | tr '\n' ' ')"
! findmnt -rno TARGET | grep -q '^/run/media/[^/]*/.*vda' && pass disk-not-system || fail disk-not-system "?"
[ "$(systemctl is-active osyr-diskwatch)" = active ] && pass diskwatch-running || fail diskwatch-running "$(systemctl status osyr-diskwatch --no-pager 2>&1 | tail -3 | tr '\n' ' ')"

# --- [files] Files and help for the agent (osyr files, osyr doc) -----------------------------------
mkdir -p ~/Documents/Bills; echo "Electricity bill October 54 EUR" > ~/Documents/Bills/bill-october.txt
[ "$(osyr files find bill --json | wj 'd["data"]["files"][0]["path"]')" = "~/Documents/Bills/bill-october.txt" ] \
    && pass files-find || fail files-find "$(osyr files find bill 2>&1 | tail -2)"
# A folder is found by its name too
[ "$(osyr files find bills --json | wj 'd["data"]["folders"][0]')" = "~/Documents/Bills/" ] \
    && pass files-find-folder || fail files-find-folder "$(osyr files find bills 2>&1 | tail -2)"
osyr files read Documents/Bills/bill-october.txt --json | wj 'd["data"]["text"]' | grep -q "54 EUR" && pass files-read || fail files-read "?"
# Words as people say them ("the bill of October") and a bare file name
[ "$(osyr files find 'the bill of October' --json | wj 'd["data"]["files"][0]["path"]')" = "~/Documents/Bills/bill-october.txt" ] \
    && pass files-find-phrase || fail files-find-phrase "$(osyr files find 'the bill of October' 2>&1 | tail -2)"
osyr files read bill-october.txt --json | wj 'd["data"]["text"]' | grep -q "54 EUR" && pass files-read-by-name || fail files-read-by-name "?"
# The image's own Python opens .tar.xz, .tar.bz2 and .tar.zst (v0.63.0 and before had no lzma, bz2 or zstd in it, and
# osyr files archive called every one "damaged": the suites ran on the build machine's Python; 18 Dec 2026)
python3 -c 'import lzma, bz2; from compression import zstd' 2>/tmp/pymods.err && pass python-lzma-bz2-zstd \
    || fail python-lzma-bz2-zstd "$(tail -1 /tmp/pymods.err)"
# (made by the image's own tar, xz, bzip2 and zstd, so that only the reading is Python's)
# (fixtures that cannot be made are one FAIL, and the three opens are not tried)
ad=$(mktemp -d ~/arch-XXXXXX)
if [ -n "$ad" ] && echo hello > "$ad/a.txt" && (cd "$ad" && tar -cf a.tar a.txt && xz -c a.tar > a.tar.xz &&
    bzip2 -c a.tar > a.tar.bz2 && zstd -q -c a.tar > a.tar.zst) 2>/tmp/arch2.err; then
    for f in a.tar.xz a.tar.bz2 a.tar.zst; do
        [ "$(osyr files archive list "$ad/$f" --json | wj 'd["data"]["entries"]' 2>/dev/null)" = 1 ] && pass "archive-opens-${f#a.}" \
            || fail "archive-opens-${f#a.}" "$(osyr files archive list "$ad/$f" --json 2>&1 | tail -1 | cut -c1-200)"
    done
else
    fail archive-fixtures "$(head -c 200 /tmp/arch2.err 2>/dev/null)"
fi
[ -n "$ad" ] && rm -rf "$ad"
[ "$(osyr files read .config/osyr/providers.json --json | jcode)" = FILES_PRIVATE ] && pass files-private || fail files-private "?"
[ "$(osyr files read /etc/shadow --json | jcode)" = FILES_OUTSIDE ] && pass files-outside || fail files-outside "?"
# One list of hidden places for the whole system (osyr/zones.py): what the shell tool may not
# read, osyr files does not read either, and the saved conversations are the person's alone
mkdir -p ~/.aws && echo secret > ~/.aws/credentials
[ "$(osyr files read ~/.aws/credentials --json | jcode)" = FILES_PRIVATE ] && pass files-private-list || fail files-private-list "?"
rm -rf ~/.aws
if [ -d ~/.local/share/osyr/chats ]; then
    loose=$(find ~/.local/share/osyr/chats -maxdepth 1 \( -type d ! -perm 700 -o -type f -perm /077 \) | head -3 | tr '\n' ' ')
    [ -z "$loose" ] && pass chats-private || fail chats-private "$loose"
fi
# The places of the system that are hidden only by their permissions: a search through /etc
# as the user must not be able to read them
for f in /etc/shadow /var/lib/iwd /etc/ssh/ssh_host_ed25519_key; do
    if [ -e "$f" ] && { cat "$f" >/dev/null 2>&1 || ls "$f"/* >/dev/null 2>&1; }; then fail system-secrets-root-only "$f"; f=; break; fi
done; [ -n "$f" ] && pass system-secrets-root-only
command -v pdftotext >/dev/null && pass files-pdf || fail files-pdf "no pdftotext"
osyr doc screen lock --json | wj '[s["topic"] for s in d["data"]["sections"]]' | grep -q "locked" && pass doc-topic || fail doc-topic "?"
[ "$(osyr doc quantum physics --json | jcode)" = DOC_NOT_FOUND ] && pass doc-not-found || fail doc-not-found "?"
# Running something on a schedule: found with the words people use, in English and Spanish
for q in schedule cron 'every day' 'programar tarea cada día'; do
    osyr doc $q --json | wj 'd["data"]["sections"][0]["topic"]' | grep -q "on a schedule" || { fail doc-schedule "$q"; q=; break; }
done; [ -n "$q" ] && pass doc-schedule
rm -rf ~/Documents/Bills

# --- [browser] osyr-hwtest of the browser (the Falken browser's own checks are in [falken-browser], below) ----
# The browser's osyr-hwtest (no questions; the Falken browser): real page, window, cookies, video and sound
# (the graphical session's addresses, as the sections before set them: run alone, ONLY=browser, the serial login has
# none, and the browser answers NO_SCREEN)
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
t_hw=$(date +%s); osyr-hwtest --auto --no-send --only web,usb > /tmp/hwtest-web.out 2>&1; t_hw=$(($(date +%s) - t_hw))
echo "INFO hwtest web,usb took ${t_hw} s; load $(cut -d' ' -f1-3 /proc/loadavg)"
hw() { python3 -c "import json,sys; r={x['test']:x['state'] for x in json.load(open('$HOME/.local/state/osyr/hwtest/last.json'))['results']}; print(r.get('$1'))"; }
for t in web-open web-video diskwatch; do
    [ "$(hw $t)" = ok ] && pass hwtest-$t || fail hwtest-$t "$(grep -m1 " $t " /tmp/hwtest-web.out)"
done
# (the sound needs a person's click, and --auto has nobody: that skip passes; a fail, or any other skip, does not)
if [ "$(hw web-audio)" = ok ] || { [ "$(hw web-audio)" = skip ] && grep -q " web-audio .*needs a person's click" /tmp/hwtest-web.out; }; then
    pass hwtest-web-audio
else
    fail hwtest-web-audio "$(grep -m1 " web-audio " /tmp/hwtest-web.out)"
fi
# in QEMU these are only reported (they are what has to be checked on the laptop)
# (web-open's line too: how long the page took, and whether the open's first wait ran out on the browser's first start)
for t in web-open web-window web-cookie web-codecs; do echo "INFO hwtest $(grep -m1 " $t " /tmp/hwtest-web.out)"; done
# (a page that did not open: what the browser's application and the tools left in their logs, or nothing explains it)
if [ "$(hw web-open)" != ok ]; then
    for f in apps.log tools.log; do
        tail -n 12 "$HOME/.local/state/osyr/$f" 2>/dev/null | cut -c1-600 | sed "s/^/INFO web-open $f: /"
    done
    ls "$HOME/.local/state/osyr/" 2>/dev/null | tr '\n' ' ' | cut -c1-600 | sed 's/^/INFO web-open state files: /'; echo
    for f in browser-engine.err browser-link.err browser-link.log browser-bar.err; do
        tail -n 8 "$HOME/.local/state/falken/$f" 2>/dev/null | cut -c1-500 | sed "s/^/INFO web-open $f: /"
    done
    # (the same open once more, its whole answer and how long it took: the hint says why)
    # (the tabs before and after: the one this open adds, and only that one, is closed again)
    ntabs() { OSYR_BROWSER_KEEP=cog osyr browser tabs --json 2>/dev/null | python3 -c 'import json,sys; print(len(json.load(sys.stdin)["data"]["tabs"]))' 2>/dev/null; }
    n_o=$(ntabs)
    t_o=$(date +%s); OSYR_BROWSER_KEEP=cog osyr browser open https://ccmai.org/osyr/ --new-tab --json 2>&1 | cut -c1-900 | sed 's/^/INFO web-open again: /'
    echo "INFO web-open again took $(($(date +%s) - t_o)) s; load $(cut -d' ' -f1-3 /proc/loadavg)"
    ls "$HOME/.local/state/falken/" 2>/dev/null | tr '\n' ' ' | cut -c1-400 | sed 's/^/INFO web-open falken state: /'; echo
    n_n=$(ntabs)
    [ -n "$n_o" ] && [ -n "$n_n" ] && [ "$n_n" -gt "$n_o" ] && OSYR_BROWSER_KEEP=cog osyr browser tabs --close "$n_n" --json >/dev/null 2>&1
fi

# --- [falken-browser] The Falken browser: cog without automation, its web extension, apps/browser (7 Dec) ----
# A real cog per tab with the extension in the sandboxed web process (cog --sandbox-ro-path), over HTTP on
# 127.0.0.1. What it checks only here: the page reaches the browser's link through WebKit's sandbox (read-only,
# the link's socket alone), the reader
# runs in its isolated world (the page cannot see it), password fields are refused and never read, a form's press
# asks with dots, the tab's window lands on workspace 2, and no WebDriver runs.
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
export FALKEN_AUDIT=/tmp/falken-audit.jsonl
# (with OSYR Browser in the image "the browser" is that one: these are the Falken browser's own checks, so this
# section says which it means, as its address prompt and its tab bar do. The new browser's tools: [other-browser-b])
export OSYR_BROWSER_KEEP=cog
mkdir -p /tmp/fbt
cat > /tmp/fbt/index.html <<'HTML'
<html><head><meta charset="utf-8"><title>Falken browser test</title></head><body>
<h1>Hello from the Falken test page</h1><p>Café con leche</p>
<a href="/login.html">Sign in</a>
<button onclick="document.title='pressed'">Press me</button>
<script>window.seen = typeof window.__falken + typeof window.__falkenSensitive;</script>
</body></html>
HTML
cat > /tmp/fbt/login.html <<'HTML'
<html><head><title>Sign in</title></head><body><form action="/session" method="post">
<input name="email" placeholder="Email"><input type="password" name="password" value="hunter2-vm">
<button type="submit">Sign in</button></form></body></html>
HTML
python3 -m http.server 8766 --bind 127.0.0.1 -d /tmp/fbt >/dev/null 2>&1 & FBSRV=$!
sleep 1
[ -f /usr/lib/falken-browser/extensions/libfalken-browser.so ] && pass fbrowser-extension-installed || fail fbrowser-extension-installed "no library"
cog --help-all 2>&1 | grep -q -- --sandbox-ro-path && pass fbrowser-cog-sandbox-path || fail fbrowser-cog-sandbox-path "cog without the patch"
# (a loaded build machine without KVM: the first page can take longer than the open's own wait. A command that
# does not move the page is run again while it answers PAGE_NOT_READY; one that moves it (open, follow, back) runs
# once, then the page on show is read until it is the one expected. Every wait has a limit (60 s) and a FAIL line)
# (--foreground: a command in a process group of its own would not be the person's own, and be refused for lack
# of the chat's grant, docs/SECURITY.md)
fbretry() { fbend=$(( $(date +%s) + 60 )); while :; do fbout=$(timeout --foreground 60 "$@" 2>&1)
    [ "$(echo "$fbout" | jcode 2>/dev/null)" = PAGE_NOT_READY ] && [ "$(date +%s)" -lt $fbend ] || break; sleep 2; done
    echo "$fbout"; }
fbreadwait() { fbend=$(( $(date +%s) + 60 )); while [ "$(date +%s)" -lt $fbend ]; do
    timeout --foreground 60 osyr browser read --json 2>/dev/null | wj "$1" 2>/dev/null | grep -qx True && return 0; sleep 2; done; return 1; }
fbreadnow() { timeout --foreground 60 osyr browser read --json 2>&1 | wj 'd.get("code"), d.get("data", {}).get("url"), d.get("data", {}).get("title")' 2>&1 | tail -c 200; }
# (when the first engine's window comes, in seconds from the open: the application places it on workspace 2 only
# if it comes within its wait, browser_app.WINDOW_WAIT)
rm -f /tmp/fbwin.first; (fbw0=$(date +%s); while [ $(( $(date +%s) - fbw0 )) -lt 120 ]; do
    swaymsg -t get_tree 2>/dev/null | grep -q '"app_id": "falken-browser\.' && { echo $(( $(date +%s) - fbw0 )) > /tmp/fbwin.first; break; }
    sleep 0.5; done) & FBWS=$!
r=$(timeout --foreground 90 osyr browser open http://127.0.0.1:8766/ --json 2>&1)
[ "$(echo "$r" | jcode)" = PAGE_NOT_READY ] || [ "$(echo "$r" | jcode)" = OK ] || fail fbrowser-open "$(echo "$r" | tail -c 300)"
fbreadwait '"Hello from the Falken test page" in d["data"]["text"] and any("button: Press me" in i for i in d["data"]["items"])' \
    && pass fbrowser-open-read || fail fbrowser-open-read "$(echo "$r" | tail -c 300) $(ls -la /run/user/$(id -u)/falken/browser 2>&1 | tr '\n' ' ')"
# Only http(s): file: would give the model local files (the old osyr web's web-no-file-url)
[ "$(osyr browser open file:///etc/passwd --json | jcode)" = BAD_ADDRESS ] && pass fbrowser-no-file-url || fail fbrowser-no-file-url "file:// was opened"
[ "$(stat -c %a /run/user/$(id -u)/falken/browser 2>/dev/null)" = 700 ] && [ "$(stat -c %a /run/user/$(id -u)/falken/browser-link 2>/dev/null)" = 700 ] \
    && pass fbrowser-socket-folder-700 || fail fbrowser-socket-folder-700 "$(stat -c %a /run/user/$(id -u)/falken/browser /run/user/$(id -u)/falken/browser-link 2>&1)"
# The sandbox sees one folder of the runtime folder, with the link's socket alone (no tabs.json, no page sockets)
[ "$(ls -A /run/user/$(id -u)/falken/browser-link 2>&1)" = link.sock ] && pass fbrowser-link-folder-alone || fail fbrowser-link-folder-alone "$(ls -A /run/user/$(id -u)/falken/browser-link 2>&1)"
ls /run/user/$(id -u)/falken/browser/*.*.sock >/dev/null 2>&1 && fail fbrowser-no-page-sockets "$(ls /run/user/$(id -u)/falken/browser)" || pass fbrowser-no-page-sockets
# WebKit's cache in the profile, not in ~/.cache (the boxes and the shell see that)
[ -d "$HOME/.local/share/falken/browser/cache" ] && [ ! -e "$HOME/.cache/falken/browser" ] && pass fbrowser-cache-hidden \
    || fail fbrowser-cache-hidden "$(ls -d "$HOME/.local/share/falken/browser/cache" "$HOME/.cache/falken/browser" 2>&1)"
[ ! -e /usr/bin/WPEWebDriver ] && pass fbrowser-no-webdriver-file || fail fbrowser-no-webdriver-file "the file is in the image"
pgrep -x WPEWebDriver >/dev/null && fail fbrowser-no-webdriver "WPEWebDriver runs" || pass fbrowser-no-webdriver
pgrep -af 'cog .*--automation' >/dev/null && fail fbrowser-no-automation "$(pgrep -af cog | head -c 200)" || pass fbrowser-no-automation
pgrep -af 'bwrap.*WPEWebProcess' >/dev/null && pass fbrowser-web-process-sandboxed || echo "INFO fbrowser web process: $(pgrep -af WPEWebProcess | head -c 200)"
fbws() { swaymsg -t get_tree | python3 -c 'import json,sys
def walk(n, ws=None):
    if n.get("type") == "workspace": ws = n.get("name")
    if str(n.get("app_id") or "").startswith("falken-browser."): print(ws)
    for c in n.get("nodes", []) + n.get("floating_nodes", []): walk(c, ws)
walk(json.load(sys.stdin))'; }
# (without KVM cog's window can come long after its page: 30 s after the open on 20 Dec 2026; up to 90 s here)
i=0; while [ $i -lt 90 ] && ! fbws | grep -qx 2; do sleep 1; i=$((i+1)); done
fbws | grep -qx 2 && pass fbrowser-on-workspace-2 || fail fbrowser-on-workspace-2 "$(swaymsg -t get_tree | grep -o '"app_id": "[^"]*"' | tr '\n' ' ')"
echo "INFO fbrowser the first window came $(cat /tmp/fbwin.first 2>/dev/null || echo 'not within 120') s after the open, on workspace $(fbws | tr '\n' ' ')"
kill $FBWS 2>/dev/null
[ "$(osyr browser find cafe --json | wj 'd["data"]["total"]')" = 1 ] && pass fbrowser-find || fail fbrowser-find "?"
r=$(fbretry osyr browser press 2 --json)
[ "$(echo "$r" | jcode)" = OK ] && fbreadwait 'd["data"]["title"] == "pressed"' && pass fbrowser-press-button || fail fbrowser-press-button "$(echo "$r" | tail -c 200) now: $(fbreadnow)"
r=$(timeout --foreground 90 osyr browser follow 1 --json 2>&1)
# (the follow's own answer may come before the next page: the page on show decides, up to 60 s)
fbreadwait 'd["data"]["title"] == "Sign in" and d["data"]["url"].endswith("/login.html")' && pass fbrowser-follow \
    || fail fbrowser-follow "$(echo "$r" | tail -c 200) now: $(fbreadnow)"
r=$(fbretry osyr browser fill 2 x --json)
[ "$(echo "$r" | jcode)" = SENSITIVE_FIELD ] && pass fbrowser-no-password || fail fbrowser-no-password "$(echo "$r" | tail -c 200)"
# words the person did not type are asked first (the page's script reads a field as it is written); theirs are not
r=$(fbretry osyr browser fill 1 other@example.org --json)
[ "$(echo "$r" | jcode)" = CONFIRM_REQUIRED ] && pass fbrowser-fill-asks || fail fbrowser-fill-asks "$(echo "$r" | tail -c 200)"
# (and written once confirmed; "the words the person typed need no question" is the assistant's path, which with OSYR
# Browser in the image never reaches the Falken browser: tests/browser_cases.py)
fbtok=$(echo "$r" | wj 'd.get("confirm") if isinstance(d.get("confirm"), str) else (d.get("confirm") or {}).get("token")')
r=$(fbretry osyr browser fill 1 other@example.org --confirm "$fbtok" --json)
[ "$(echo "$r" | jcode)" = OK ] && pass fbrowser-fill || fail fbrowser-fill "$(echo "$r" | tail -c 200)"
r=$(fbretry osyr browser press 3 --json)
[ "$(echo "$r" | jcode)" = CONFIRM_REQUIRED ] && echo "$r" | grep -q "••••••" && ! echo "$r" | grep -q hunter2-vm \
    && pass fbrowser-form-asks-with-dots || fail fbrowser-form-asks-with-dots "$(echo "$r" | tail -c 300)"
# (not in WebKit's HTTP cache, browser/cache: it keeps what the site sent, and this test page has the password in
# its own source, value="hunter2-vm"; whether it is written there in time is chance)
grep -rlq --exclude-dir=cache hunter2-vm "$HOME/.local/share/falken" /tmp/falken-audit.jsonl 2>/dev/null \
    && fail fbrowser-password-never-kept "$(grep -rl --exclude-dir=cache hunter2-vm "$HOME/.local/share/falken" /tmp/falken-audit.jsonl 2>/dev/null | head -3 | tr '\n' ' ')" \
    || pass fbrowser-password-never-kept
r=$(timeout --foreground 90 osyr browser back --json 2>&1)
fbreadwait 'd["data"]["title"] in ("Falken browser test", "pressed")' && pass fbrowser-back || fail fbrowser-back "$(echo "$r" | tail -c 200) now: $(fbreadnow)"
# The window shows where the person is (18-19 Dec 2026, cog's second patch): the title bar has the page's title and the
# site of the engine's own address, the keys are cog's (Alt+Left, Alt+Right, F5) and Ctrl+L shows the address in full.
# (the title as sway has it, of the one tab's window; empty when there is none. Its number is not 1: the tabs that
# [browser]'s hwtest opened before had the first ones, and a number is not used again, 25 Dec 2026)
fbname() { swaymsg -t get_tree | python3 -c 'import json,sys
def walk(n):
    if str(n.get("app_id") or "").startswith("falken-browser.t"): print(n.get("name")); return True
    return any(walk(c) for c in n.get("nodes", []) + n.get("floating_nodes", []))
walk(json.load(sys.stdin))'; }
fbkey() { swaymsg '[app_id="^falken-browser\.t"] focus' >/dev/null; sleep 1; wtype "$@"; }
# (no KVM in the test QEMU: everything waits by polling, up to 60 s, never a fixed sleep)
fbwait() { fbw=0; while [ $fbw -lt 60 ]; do "$@" && return 0; sleep 1; fbw=$((fbw+1)); done; return 1; }
fbread() { osyr browser read --json 2>/dev/null; }
fburl_is() { [ "$(fbread | wj 'd["data"]["url"]' 2>/dev/null)" = "$1" ]; }
fbname_re() { fbname | grep -qE "$1"; }
fbmenu_up() { pgrep -x wmenu >/dev/null; }
fbmenu_gone() { ! pgrep -x wmenu >/dev/null; }
# what a failure shows: the read's code and address, the prompt, the engine's last lines (addresses without queries)
fbwhy() { echo "read=$(fbread | wj 'd.get("code"), d["data"].get("url")' 2>/dev/null) wmenu=[$(pgrep -a wmenu | head -1)]" \
    "engine=[$(tail -n 3 "$HOME/.local/state/falken/browser-engine.err" 2>/dev/null | sed -E 's/\?[^ >]*//g' | tr '\n' ' ' | cut -c1-300)]"; }
fbwait fbname_re '127\.0\.0\.1'
fbname | grep -qE '^\[127\.0\.0\.1 \(not secure\)\] (Falken browser test|pressed)$' && pass fbrowser-title-page-and-site || fail fbrowser-title-page-and-site "$(fbname)"
[ "$(fbname)" != Cog ] && ! fbname | grep -qx Cog && pass fbrowser-title-not-cog || fail fbrowser-title-not-cog "Cog"
fbkey -M alt -k Right -m alt
fbwait fburl_is http://127.0.0.1:8766/login.html && pass fbrowser-key-alt-right || fail fbrowser-key-alt-right "$(fbwhy)"
fbwait fbname_re '^\[127\.0\.0\.1 \(not secure\)\] Sign in$' && pass fbrowser-title-follows || fail fbrowser-title-follows "$(fbname)"
fbkey -M alt -k Left -m alt
fbwait fburl_is http://127.0.0.1:8766/ && pass fbrowser-key-alt-left || fail fbrowser-key-alt-left "$(fbwhy)"
fbkey -k F5; sleep 1
fbwait fburl_is http://127.0.0.1:8766/ && [ "$(fbread | jcode)" = OK ] && pass fbrowser-key-f5 || fail fbrowser-key-f5 "$(fbwhy)"
fbkey -M ctrl -k l -m ctrl
# (the label says the site; the address itself is the menu's first item, on its input: never on a command line)
if fbwait fbmenu_up; then
    fbmenu=$(pgrep -a wmenu | head -1)
    echo "$fbmenu" | grep -q '127.0.0.1 (not secure)   Open or search:' && ! echo "$fbmenu" | grep -q 'http://' \
        && pass fbrowser-key-ctrl-l-address || fail fbrowser-key-ctrl-l-address "$fbmenu"
    # a typed address opens in this window's tab, and nobody else's (Shift+Enter: exactly what was typed)
    wtype "http://127.0.0.1:8766/login.html"; wtype -M shift -k Return -m shift
    fbwait fburl_is http://127.0.0.1:8766/login.html && pass fbrowser-key-ctrl-l-opens || fail fbrowser-key-ctrl-l-opens "$(fbwhy)"
else
    fail fbrowser-key-ctrl-l-address "no prompt in 60 s: $(fbwhy)"
    fail fbrowser-key-ctrl-l-opens "no prompt"
fi
fbwait fbmenu_gone
fbkey -M ctrl -k l -m ctrl
if fbwait fbmenu_up; then
    wtype -k Escape
    fbwait fbmenu_gone && pass fbrowser-ctrl-l-escape || fail fbrowser-ctrl-l-escape "the prompt stayed"
else fail fbrowser-ctrl-l-escape "no prompt in 60 s: $(fbwhy)"; fi
r=$(osyr browser open http://127.0.0.1:8766/login.html --new-tab --json | jcode)
[ "$r" = OK ] && [ "$(osyr browser tabs --json | wj 'len(d["data"]["tabs"])')" = 2 ] && pass fbrowser-tabs || fail fbrowser-tabs "$r"
osyr browser tabs --close 2 --json >/dev/null; osyr browser tabs --close 1 --json >/dev/null; sleep 1
pgrep -af 'falken-browser\.' >/dev/null && fail fbrowser-close "$(pgrep -af falken-browser | head -c 200)" || pass fbrowser-close
kill $FBSRV 2>/dev/null; unset FALKEN_AUDIT OSYR_BROWSER_KEEP

# --- [browser-clientcert] A site asks for the person's digital certificate (TLS client authentication, 19 Dec) ----
# docs/PASSWORDS-PLAN.md 6. Everything made here (a test authority, a test person): never a real certificate. A local
# TLS server that requires a certificate and one that only allows it; the test authority is trusted only while this
# runs (a bind mount over the system's bundle, undone at the end). The vault is a test one (XDG_DATA_HOME=$CC/share).
# What only the image shows: OSYR's cog with --client-certificate-helper, WebKit's sandbox on, the real vault process,
# its real window (floating, Esc), and that the pages' sandboxed process does not see the vault's folder.
# Nothing here waits without a limit: the script runs on the serial console, which is a terminal, so a command that
# asks for a password there would wait for ever (19 Dec 2026: the section hung twice). Every osyr command runs with
# `timeout` and without that terminal (cc: setsid, stdin /dev/null); the person's typing goes through cctty's own pty.
cc() { timeout "${CCT:-60}" setsid -w "$@" </dev/null; }
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
CC=/tmp/bcc; rm -rf $CC; mkdir -p $CC/share; chmod 700 $CC
ccssl() { (cd $CC && openssl "$@") >/dev/null 2>&1; }
ccssl req -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.pem -days 2 -subj "/CN=OSYR VM Test Authority"
ccssl req -newkey rsa:2048 -nodes -keyout me.key -out me.csr -subj "/CN=VM TEST PERSON - 99999999R/serialNumber=IDCES-99999999R"
printf 'extendedKeyUsage=clientAuth\nkeyUsage=digitalSignature\n' > $CC/me.ext
ccssl x509 -req -in me.csr -CA ca.pem -CAkey ca.key -CAcreateserial -out me.pem -days 1 -extfile me.ext
(export P12PW=vm-p12-pw-41; ccssl pkcs12 -export -in me.pem -inkey me.key -certfile ca.pem -out me.p12 -passout env:P12PW)
ccssl req -newkey rsa:2048 -nodes -keyout srv.key -out srv.csr -subj "/CN=127.0.0.1"
printf 'subjectAltName=IP:127.0.0.1\nextendedKeyUsage=serverAuth\n' > $CC/srv.ext
ccssl x509 -req -in srv.csr -CA ca.pem -CAkey ca.key -CAcreateserial -out srv.pem -days 1 -extfile srv.ext
ccssl req -x509 -newkey rsa:2048 -nodes -keyout self.key -out self.pem -days 1 -subj "/CN=127.0.0.1" -addext "subjectAltName=IP:127.0.0.1"
cat > $CC/server.py <<'PY'
import http.server, json, ssl, sys
mode, port, log = sys.argv[1], int(sys.argv[2]), sys.argv[3]
name = sys.argv[5] if len(sys.argv) > 5 else "srv"
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        c = self.connection.getpeercert()
        cn = dict(x[0] for x in c["subject"]).get("commonName") if c else None
        open(log, "a").write(json.dumps({"path": self.path, "cn": cn}) + "\n")
        body = f"<html><head><title>hello {cn}</title></head><body>hello {cn}</body></html>".encode()
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain(sys.argv[4] + f"/{name}.pem", sys.argv[4] + f"/{name}.key")
ctx.verify_mode = ssl.CERT_REQUIRED if mode == "required" else ssl.CERT_OPTIONAL
ctx.load_verify_locations(sys.argv[4] + "/ca.pem")
ctx.options |= ssl.OP_NO_TICKET; ctx.num_tickets = 0   # (no resumed sessions: each connection a full handshake)
class S(http.server.ThreadingHTTPServer):
    daemon_threads = True
    def finish_request(self, request, address):   # (each handshake in its own thread)
        try:
            request.settimeout(60); tls = ctx.wrap_socket(request, server_side=True)
        except OSError:
            return
        self.RequestHandlerClass(tls, address, self)
S(("127.0.0.1", port), H).serve_forever()
PY
cat > $CC/prompt_fake.py <<'PY'
import json, os, socket, sys
path, record, answer = sys.argv[1], sys.argv[2], sys.argv[3]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.connect(path); f = s.makefile("rwb")
f.write(json.dumps({"token": os.environ["OSYR_VAULT_PROMPT_TOKEN"]}).encode() + b"\n"); f.flush()
q = json.loads(f.readline()); open(record, "a").write(json.dumps(q) + "\n")
key = q["choices"][0]["key"] if open(answer).read().strip() == "first" and q["choices"] else None
f.write(json.dumps({"key": key}).encode() + b"\n"); f.flush()
PY
# (answers each prompt that shows, in a pty of its own: what the person types; the answers in CCPAIRS, never in
# argv. At most 90 s: then the program is killed and CCTTY-TIMEOUT is printed)
cctty() { python3 - "$@" <<'PYEOF'
import json, os, pty, select, signal, sys, time
pairs, argv = json.loads(os.environ.pop("CCPAIRS")), sys.argv[1:]
pid, fd = pty.fork()
if pid == 0:
    os.execvp(argv[0], argv)
out, end, done = b"", time.time() + 90, False
while time.time() < end:
    if not select.select([fd], [], [], 1)[0]:
        if os.waitpid(pid, os.WNOHANG)[0]:
            done = True
            break
        continue
    try:
        b = os.read(fd, 1024)
    except OSError:
        break
    if not b:
        break
    out += b
    while pairs and pairs[0][0].encode() in out[-300:]:
        time.sleep(0.1); os.write(fd, pairs.pop(0)[1].encode() + b"\n"); out += b"<<>>"
if not done:
    if time.time() >= end:
        out += b"\nCCTTY-TIMEOUT\n"
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        os.waitpid(pid, 0)
    except OSError:
        pass
sys.stdout.write(out.decode(errors="replace"))
PYEOF
}
cat /etc/ssl/certs/ca-certificates.crt $CC/ca.pem > $CC/bundle.crt
echo "$PW" | timeout 30 sudo -S -p "" mount --bind $CC/bundle.crt /etc/ssl/certs/ca-certificates.crt \
    && pass bcc-trust-test-authority || fail bcc-trust-test-authority "the bind mount (sudo) failed"
python3 $CC/server.py required 8771 $CC/required.jsonl $CC & CCS1=$!
python3 $CC/server.py optional 8772 $CC/optional.jsonl $CC & CCS2=$!
sleep 1
export XDG_DATA_HOME=$CC/share
CCM="vm master password 9"
cc cog --help-all 2>&1 | grep -q -- --client-certificate-helper && pass bcc-cog-option || fail bcc-cog-option "cog without the patch 0002 (make cog-dirclean)"
[ -x /usr/lib/osyr/osyr-vault-cert ] && pass bcc-helper-installed || fail bcc-helper-installed "no /usr/lib/osyr/osyr-vault-cert"
[ "$(cc osyr passwords certificate import $CC/me.p12 --json | jcode)" = USER_ONLY ] && pass bcc-import-person-only || fail bcc-import-person-only "the assistant's way imported"
r=$(CCPAIRS='[["file'"'"'s password", "not it"]]' cctty osyr passwords certificate import $CC/me.p12)
echo "$r" | grep -q "not the certificate file's password" && pass bcc-wrong-password || fail bcc-wrong-password "$(echo "$r" | tail -c 200)"
r=$(CCPAIRS="[[\"file's password\", \"vm-p12-pw-41\"], [\"New master password\", \"$CCM\"], [\"same again\", \"$CCM\"]]" cctty osyr passwords certificate import $CC/me.p12)
echo "$r" | grep -q "Imported: VM TEST PERSON" && [ -f $CC/share/osyr/passwords/certificates.on ] && pass bcc-import || fail bcc-import "$(echo "$r" | tail -c 300)"
! grep -rqs "vm-p12-pw-41" "$HOME/.local/state" "$HOME/.cache" $CC/share /run/user/$(id -u) && pass bcc-file-password-not-kept || fail bcc-file-password-not-kept "found"
# Unlocked with a stand-in for the vault's window that presses the letter (the real window is checked below, with Esc)
echo first > $CC/answer
r=$(OSYR_TEST_PASSWORDS_PROMPT="[\"python3\", \"$CC/prompt_fake.py\", \"{sock}\", \"$CC/asked.jsonl\", \"$CC/answer\"]" \
    CCPAIRS="[[\"Master password\", \"$CCM\"]]" cctty osyr passwords unlock)
r=$(cc osyr browser open https://127.0.0.1:8771/yes --json 2>&1)
# (without KVM the page can come after open answers, PAGE_NOT_READY: read again, at most 60 s)
i=0; while [ $i -lt 30 ] && ! echo "$r" | grep -q '"title": "hello VM TEST PERSON'; do
    sleep 2; i=$((i+1)); r=$(cc osyr browser read --json 2>&1); done
[ "$(echo "$r" | wj 'd["data"].get("title")' 2>/dev/null)" = "hello VM TEST PERSON - 99999999R" ] && grep -q '"/yes", "cn": "VM TEST PERSON' $CC/required.jsonl \
    && pass bcc-yes-sends-certificate || fail bcc-yes-sends-certificate "$(echo "$r" | tail -c 300) $(cat $CC/required.jsonl 2>&1 | tail -2)"
grep -q '"site": "127.0.0.1:8771"' $CC/asked.jsonl && ! grep -q PRIVATE $CC/asked.jsonl && pass bcc-window-names-site \
    || fail bcc-window-names-site "$(tail -c 300 $CC/asked.jsonl 2>&1)"
n=$(wc -l < $CC/asked.jsonl)
cc osyr browser reload --json >/dev/null 2>&1; sleep 3
[ "$(wc -l < $CC/asked.jsonl)" = "$n" ] && [ "$(grep -c '"cn": "VM TEST PERSON' $CC/required.jsonl)" -ge 2 ] && pass bcc-once-per-site-per-tab \
    || fail bcc-once-per-site-per-tab "asked $(wc -l < $CC/asked.jsonl) times; $(tail -c 200 $CC/required.jsonl)"
# Which process touches the key: the pages' process (in bubblewrap) does not see the vault's folder; the network
# process (WebKit's, not sandboxed: it does the TLS) and cog do; nothing writes the key anywhere
wp=$(pgrep -n WPEWebProcess)
[ -n "$wp" ] && ls /proc/$wp/root/usr >/dev/null 2>&1 && ! ls /proc/$wp/root$CC/share/osyr >/dev/null 2>&1 \
    && ! ls /proc/$wp/root$HOME/.local/share/osyr >/dev/null 2>&1 && pass bcc-page-process-no-vault \
    || fail bcc-page-process-no-vault "pid=$wp $(ls /proc/$wp/root$CC/share 2>&1 | head -c 200)"
pgrep -af 'bwrap.*WPEWebProcess' >/dev/null && pass bcc-page-process-sandboxed || echo "INFO bcc page process: $(pgrep -af WPEWebProcess | head -c 200)"
kf=$(sed -n 5p $CC/me.key)
ccwhere="$HOME/.local/state $HOME/.cache $HOME/.local/share/falken $CC/share /run/user/$(id -u)"
! grep -rqsF -- "$kf" $ccwhere && pass bcc-key-never-written || fail bcc-key-never-written "$(grep -rlsF -- "$kf" $ccwhere | head -3)"
# (the helper's own process: cog's command line names it too, in --client-certificate-helper=)
cch=$(pgrep -af osyr-vault-cert | grep -v -- --client-certificate-helper=)
[ -z "$cch" ] && pass bcc-helper-ends || fail bcc-helper-ends "$cch"
# A server whose own certificate is not trusted asks for one: no window (the helper checks the server first), nothing
python3 $CC/server.py required 8773 $CC/self.jsonl $CC self & CCS3=$!
sleep 1; n=$(wc -l < $CC/asked.jsonl)
cc osyr browser open https://127.0.0.1:8773/self --json >/dev/null 2>&1; sleep 6
[ "$(wc -l < $CC/asked.jsonl)" = "$n" ] && [ ! -s $CC/self.jsonl ] \
    && grep -q '"UNTRUSTED_SERVER"' "$HOME/.local/state/osyr/passwords.log" && pass bcc-untrusted-server-not-asked \
    || fail bcc-untrusted-server-not-asked "asked $(wc -l < $CC/asked.jsonl) (was $n); $(cat $CC/self.jsonl 2>&1 | head -c 200)"
kill $CCS3 2>/dev/null
cc osyr browser tabs --close 1 --json >/dev/null 2>&1; sleep 1
# The vault locks: the tab that had the yes does not send it again without asking (the vault's window opens)
cc osyr browser open https://127.0.0.1:8771/again --json >/dev/null 2>&1
# (a slow VM: the page must have come with the certificate before the vault is locked, or the reload tests nothing)
i=0; while [ $i -lt 60 ] && ! grep -q '"path": "/again"' $CC/required.jsonl; do sleep 1; i=$((i+1)); done
[ $i -lt 60 ] || fail bcc-lock-setup "the page with the yes did not come in 60 s; $(tail -c 200 $CC/required.jsonl)"
sleep 2
c1=$(grep -c '"cn": "VM TEST PERSON' $CC/required.jsonl)
cc osyr passwords lock >/dev/null 2>&1; sleep 1
(cc osyr browser reload --json >/dev/null 2>&1 &)
i=0; while [ $i -lt 60 ] && ! timeout 10 swaymsg -t get_tree | grep -q '"app_id": "falken-passwords"'; do sleep 1; i=$((i+1)); done
asked_again=$i
sleep 1; timeout 10 wtype -k Escape; sleep 4
[ "$asked_again" -lt 60 ] && [ "$(grep -c '"cn": "VM TEST PERSON' $CC/required.jsonl)" = "$c1" ] \
    && pass bcc-lock-forgets-yes || fail bcc-lock-forgets-yes "window after ${asked_again}s; $(tail -c 300 $CC/required.jsonl)"
cc osyr browser tabs --close 1 --json >/dev/null 2>&1; sleep 1
# The real window of the vault: floating, it names the site; Esc sends nothing and the page that only allows a
# certificate loads without one
cc osyr passwords lock >/dev/null 2>&1
CCPAIRS="[[\"Master password\", \"$CCM\"]]" cctty osyr passwords unlock >/dev/null
(cc osyr browser open https://127.0.0.1:8772/esc --json > $CC/esc.json 2>&1 &)
i=0; while [ $i -lt 40 ] && ! timeout 10 swaymsg -t get_tree | grep -q '"app_id": "falken-passwords"'; do sleep 1; i=$((i+1)); done
timeout 10 swaymsg -t get_tree | python3 -c 'import json,sys
def walk(n, fl=False):
    if n.get("app_id") == "falken-passwords": print("floating" if fl else "tiled")
    for c in n.get("nodes", []): walk(c, fl)
    for c in n.get("floating_nodes", []): walk(c, True)
walk(json.load(sys.stdin))' | grep -qx floating && pass bcc-real-window-floats || fail bcc-real-window-floats "$(timeout 10 swaymsg -t get_tree | grep -o '"app_id": "[^"]*"' | tr '\n' ' ')"
sleep 1; timeout 10 wtype -k Escape; sleep 4
grep -q '"/esc", "cn": null' $CC/optional.jsonl && pass bcc-esc-sends-nothing || fail bcc-esc-sends-nothing "$(cat $CC/esc.json | tail -c 200) $(cat $CC/optional.jsonl 2>&1)"
cc osyr browser tabs --close 1 --json >/dev/null 2>&1; sleep 1
cc osyr passwords lock >/dev/null 2>&1
grep -q '"event": "certificate"' "$HOME/.local/state/osyr/passwords.log" && ! grep -q "VM TEST PERSON\|127.0.0.1" "$HOME/.local/state/osyr/passwords.log" \
    && pass bcc-log-fixed-words || fail bcc-log-fixed-words "$(tail -3 "$HOME/.local/state/osyr/passwords.log" 2>&1)"
unset XDG_DATA_HOME
kill $CCS1 $CCS2 2>/dev/null
echo "$PW" | timeout 30 sudo -S -p "" umount /etc/ssl/certs/ca-certificates.crt
grep -q "OSYR VM Test" /etc/ssl/certs/ca-certificates.crt 2>/dev/null && fail bcc-trust-restored "the test authority is still trusted" || pass bcc-trust-restored
rm -rf $CC

# --- [browser-clientcert-b] A personal certificate in OSYR Browser: the vault signs, the key stays in it -----------
# docs/FIREFOX-MAIN-PLAN.md 4b, docs/SECURITY.md 13b. Everything made here (a test authority, a test person). What
# only the image shows: the policy loads the vault's PKCS#11 module into the browser, the vault takes the browser's
# main process for the browser, the browser's own dialog comes first (Return accepts it), then the vault's question
# (a stand-in presses the letter or not). The test authority is trusted only by a copy of the policy file, bound over
# the image's while this runs. Nothing waits without a limit; osyr commands run without the console's terminal.
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
CB=/tmp/bccb; rm -rf $CB; mkdir -p $CB/share; chmod 700 $CB
cbc() { timeout "${CBT:-60}" env XDG_DATA_HOME=$CB/share setsid -w "$@" </dev/null; }
cbssl() { (cd $CB && openssl "$@") >/dev/null 2>&1; }
cbssl req -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.pem -days 2 -subj "/CN=OSYR VM Test Authority"
cbssl req -newkey rsa:2048 -nodes -keyout me.key -out me.csr -subj "/CN=VM TEST PERSON - 99999999R"
printf 'extendedKeyUsage=clientAuth\nkeyUsage=digitalSignature\n' > $CB/me.ext
cbssl x509 -req -in me.csr -CA ca.pem -CAkey ca.key -CAcreateserial -out me.pem -days 1 -extfile me.ext
(export P12PW=vm-p12-pw-43; cbssl pkcs12 -export -in me.pem -inkey me.key -certfile ca.pem -out me.p12 -passout env:P12PW)
cbssl req -newkey rsa:2048 -nodes -keyout srv.key -out srv.csr -subj "/CN=127.0.0.1"
printf 'subjectAltName=IP:127.0.0.1\nextendedKeyUsage=serverAuth\n' > $CB/srv.ext
cbssl x509 -req -in srv.csr -CA ca.pem -CAkey ca.key -CAcreateserial -out srv.pem -days 1 -extfile srv.ext
cbssl req -x509 -newkey rsa:2048 -nodes -keyout self.key -out self.pem -days 1 -subj "/CN=127.0.0.1" -addext "subjectAltName=IP:127.0.0.1"
cat > $CB/server.py <<'PY'
import http.server, json, ssl, sys
port, log, d, name = int(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        c = self.connection.getpeercert()
        cn = dict(x[0] for x in c["subject"]).get("commonName") if c else None
        open(log, "a").write(json.dumps({"path": self.path, "cn": cn}) + "\n")
        body = f"<html><head><title>hello {cn}</title></head><body>hello {cn}</body></html>".encode()
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain(f"{d}/{name}.pem", f"{d}/{name}.key")
ctx.verify_mode = ssl.CERT_OPTIONAL
ctx.load_verify_locations(d + "/ca.pem")
ctx.options |= ssl.OP_NO_TICKET; ctx.num_tickets = 0
class S(http.server.ThreadingHTTPServer):
    daemon_threads = True
    def finish_request(self, request, address):
        open(log, "a").write(json.dumps({"connected": True}) + "\n")   # (before the handshake: the browser came)
        try:
            request.settimeout(600); tls = ctx.wrap_socket(request, server_side=True)
        except OSError as e:   # (said: why a handshake ended tells a failed check what failed)
            open(log, "a").write(json.dumps({"handshake": str(e)[:120]}) + "\n")
            return
        self.RequestHandlerClass(tls, address, self)
S(("127.0.0.1", port), H).serve_forever()
PY
cat > $CB/prompt_fake.py <<'PY'
import json, os, socket, sys
path, record, answer = sys.argv[1], sys.argv[2], sys.argv[3]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.connect(path); f = s.makefile("rwb")
f.write(json.dumps({"token": os.environ["OSYR_VAULT_PROMPT_TOKEN"]}).encode() + b"\n"); f.flush()
q = json.loads(f.readline()); open(record, "a").write(json.dumps(q) + "\n")
key = q["choices"][0]["key"] if open(answer).read().strip() == "first" and q["choices"] else None
f.write(json.dumps({"key": key}).encode() + b"\n"); f.flush()
PY
cbtty() { XDG_DATA_HOME=$CB/share python3 - "$@" <<'PYEOF'
import json, os, pty, select, signal, sys, time
pairs, argv = json.loads(os.environ.pop("CBPAIRS")), sys.argv[1:]
pid, fd = pty.fork()
if pid == 0:
    os.execvp(argv[0], argv)
out, end, done = b"", time.time() + 90, False
while time.time() < end:
    if not select.select([fd], [], [], 1)[0]:
        if os.waitpid(pid, os.WNOHANG)[0]:
            done = True
            break
        continue
    try:
        b = os.read(fd, 1024)
    except OSError:
        break
    if not b:
        break
    out += b
    while pairs and pairs[0][0].encode() in out[-300:]:
        time.sleep(0.1); os.write(fd, pairs.pop(0)[1].encode() + b"\n"); out += b"<<>>"
if not done:
    if time.time() >= end:
        out += b"\nCBTTY-TIMEOUT\n"
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        os.waitpid(pid, 0)
    except OSError:
        pass
sys.stdout.write(out.decode(errors="replace"))
PYEOF
}
CBPOL=/etc/osyr-browser/policies/policies.json
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); d["policies"]["Certificates"]={"Install":[sys.argv[2]]}; json.dump(d, open(sys.argv[3],"w"))' $CBPOL $CB/ca.pem $CB/policies.json
chmod 755 $CB; chmod 644 $CB/ca.pem $CB/policies.json; chmod 700 $CB/share
echo "$PW" | timeout 30 sudo -S -p "" mount --bind $CB/policies.json $CBPOL && pass bccb-trust-test-authority || fail bccb-trust-test-authority "the bind mount (sudo) failed"
python3 $CB/server.py 8781 $CB/yes.jsonl $CB srv & CBS1=$!
python3 $CB/server.py 8783 $CB/self.jsonl $CB self & CBS3=$!
sleep 1
/usr/lib/osyr/osyr-other-browser --quit >/dev/null 2>&1; sleep 3
CBM="vm master password 11"
[ -f /usr/lib/osyr/libosyr-vault-pkcs11.so ] && pass bccb-module-installed || fail bccb-module-installed "no /usr/lib/osyr/libosyr-vault-pkcs11.so"
r=$(CBPAIRS="[[\"file's password\", \"vm-p12-pw-43\"], [\"New master password\", \"$CBM\"], [\"same again\", \"$CBM\"]]" cbtty osyr passwords certificate import $CB/me.p12)
echo "$r" | grep -q "Imported: VM TEST PERSON" && pass bccb-import || fail bccb-import "$(echo "$r" | tail -c 300)"
echo first > $CB/answer
# (without KVM the first start takes minutes, longer than any handshake waits: the browser is opened once before)
# (and the browser gives a TLS handshake 30 s, which without KVM ends before its certificate dialog can be answered:
# "the connection has timed out" and no dialog, 28 Dec 2026. Longer in this test's profile only)
mkdir -p $HOME/.local/share/falken/other-browser/profile; echo 'user_pref("network.http.tls-handshake-timeout", 600);' >> $HOME/.local/share/falken/other-browser/profile/user.js
(timeout 200 /usr/lib/osyr/osyr-other-browser >/dev/null 2>&1 &)
i=0; while [ $i -lt 90 ] && ! swaymsg -t get_tree | grep -q '"app_id": "osyr-browser"'; do sleep 3; i=$((i + 1)); done; sleep 60
cbunlock() { OSYR_TEST_PASSWORDS_PROMPT="[\"python3\", \"$CB/prompt_fake.py\", \"{sock}\", \"$CB/asked.jsonl\", \"$CB/answer\"]" \
    CBPAIRS="[[\"Master password\", \"$CBM\"]]" cbtty osyr passwords unlock >/dev/null; }
cbc osyr passwords lock >/dev/null 2>&1; cbunlock; : > $CB/asked.jsonl
# Another program of the person's: neither the list nor a signature, asked the module's way or without its hello
r=$(python3 -I -c '
import json, os, socket
for req in ({"op": "certificate-hello"}, {"op": "certificate-tokens"},
            {"op": "certificate-sign", "id": "0" * 12, "how": "ecdsa", "digest": ""}):
    s = socket.socket(socket.AF_UNIX); s.settimeout(20); s.connect(os.environ["XDG_RUNTIME_DIR"] + "/osyr/passwords/vault.sock")
    s.sendall(json.dumps(req).encode() + b"\n"); print(json.loads(s.makefile().readline()).get("code"))' 2>&1 | tr '\n' ' ')
[ "$r" = "NOT_BROWSER NOT_BROWSER NOT_BROWSER " ] && pass bccb-other-program-not-browser || fail bccb-other-program-not-browser "$r"
# cbyes <path>: opens the page, waits for the browser's own dialog and only then presses Return on it, until the
# vault is asked (at most about 3 minutes). No key before the dialog is there: when Firefox 153 closes it without an
# answer (Esc, another address, the tab closed), it remembers "no certificate" for that host until the browser is
# restarted, and every later visit gets no certificate and no question (seen 29 Dec 2026, also after runs that
# pressed Return blindly). The dialog is inside the browser's window, so it is told by its accent-blue button.
cat > $CB/dlg.py <<'PY'
import json, subprocess, sys
def find(n):
    if n.get("app_id") == "osyr-browser" and n.get("focused"):
        return n["rect"]
    for x in n.get("nodes", []) + n.get("floating_nodes", []):
        r = find(x)
        if r:
            return r
r = find(json.loads(subprocess.run(["swaymsg", "-t", "get_tree"], capture_output=True).stdout))
if not r:
    sys.exit(2)
area = "%d,%d %dx%d" % (r["x"], r["y"] + 110, r["width"], r["height"] - 110)   # (below the toolbar)
p = subprocess.run(["grim", "-t", "ppm", "-g", area, "-"], capture_output=True).stdout.split(b"\n", 3)
w, h = map(int, p[1].split())
rows = 0
for y in range(0, h, 2):
    line, run, best = p[3][y * w * 3:(y + 1) * w * 3], 0, 0
    for x in range(0, len(line) - 2, 6):   # (every second pixel)
        run = run + 1 if line[x] < 40 and 70 < line[x + 1] < 135 and line[x + 2] > 200 else 0
        best = max(best, run)
    rows += best >= 20
sys.exit(0 if rows >= 6 else 1)
PY
cbasked() { grep -c '"certificate-sign"' $CB/asked.jsonl 2>/dev/null; }
cbdialog() { swaymsg '[app_id="osyr-browser"] focus' >/dev/null 2>&1; timeout 30 python3 -I $CB/dlg.py 2>/dev/null; }
cbyes() { n0=$(cbasked); (timeout 200 /usr/lib/osyr/osyr-other-browser "https://127.0.0.1:8781/$1" >/dev/null 2>&1 &)
    end=$(($(date +%s) + 180))
    while [ $(date +%s) -lt $end ] && [ "$(cbasked)" = "$n0" ]; do
        if cbdialog; then
            sleep 2; timeout 10 wtype -k Return; w=0; while [ $w -lt 10 ] && [ "$(cbasked)" = "$n0" ]; do sleep 2; w=$((w + 1)); done
        else
            sleep 3
        fi
    done
    # (the page itself comes later than the vault's question on a slow machine: waited for, a minute at most)
    w=0; while [ $w -lt 20 ] && ! grep -qs "\"path\": \"/$1\"" $CB/yes.jsonl; do sleep 3; w=$((w + 1)); done
    # (the browser remembers no choice, osyr.js: it asks once for every connection, and a page makes more than one.
    # A dialog left open here was answered by the next visit's Return, whose own page then waited for ever behind
    # its own dialog: "signed, and the page never comes", 29 Dec 2026. The ones that are left are answered now)
    w=0; while [ $w -lt 4 ] && cbdialog; do sleep 2; timeout 10 wtype -k Return; sleep 4; w=$((w + 1)); done
    sleep 3; }
cbyes yes
grep -q '"/yes", "cn": "VM TEST PERSON' $CB/yes.jsonl && pass bccb-yes-sends-certificate \
    || fail bccb-yes-sends-certificate "asked $(cbasked); $(tail -c 200 $CB/yes.jsonl 2>&1) $(tail -3 $HOME/.local/state/osyr/passwords.log 2>&1)"
# the question names the imported certificate, its authority and its end, and was asked once for this first visit
python3 -I -c '
import json, sys
q = [json.loads(x) for x in open(sys.argv[1])]
c = q[0]["certificate"]
assert len(q) == 1 and q[0]["action"] == "certificate-sign"
assert c["name"] == "VM TEST PERSON - 99999999R" and c["issuer"] == "OSYR VM Test Authority" and len(c["until"]) == 10
' $CB/asked.jsonl && pass bccb-vault-asks || fail bccb-vault-asks "$(tail -c 300 $CB/asked.jsonl)"
kf=$(sed -n 5p $CB/me.key)
cbwhere="$HOME/.local/state $HOME/.cache $HOME/.local/share/falken $HOME/.osyr-browser $CB/share /run/user/$(id -u)"
! grep -rqsF -- "$kf" $cbwhere && pass bccb-key-never-written || fail bccb-key-never-written "$(grep -rlsF -- "$kf" $cbwhere | head -3)"
# A server whose own certificate is not trusted: no question at all
n=$(cbasked); (timeout 120 /usr/lib/osyr/osyr-other-browser https://127.0.0.1:8783/self >/dev/null 2>&1 &)
# (without KVM the browser can take far longer than a few seconds to reach the server: waited for)
i=0; while [ $i -lt 24 ] && ! grep -qs '"connected"' $CB/self.jsonl; do sleep 5; i=$((i + 1)); done
sleep 15; timeout 10 wtype -k Return; sleep 5
# (the warning's tab is closed: its button is blue too, and cbdialog would take it for the dialog)
swaymsg '[app_id="osyr-browser"] focus' >/dev/null 2>&1; timeout 10 wtype -M ctrl -k w -m ctrl; sleep 3
[ "$(cbasked)" = "$n" ] && grep -q '"connected"' $CB/self.jsonl && ! grep -q '"path"' $CB/self.jsonl && pass bccb-untrusted-server-not-asked \
    || fail bccb-untrusted-server-not-asked "asked $(cbasked) (was $n); $(head -c 200 $CB/self.jsonl 2>&1)"
# cbpage: the title, address and text of the tab in front, for a fail line (which page failed, and with which error)
cbpage() { t=$(swaymsg -t get_tree | python3 -I -c 'import json,sys
def w(n):
    if n.get("app_id") == "osyr-browser": print((n.get("name") or "")[:70], end=" ")
    for x in n.get("nodes", []) + n.get("floating_nodes", []): w(x)
w(json.load(sys.stdin))' 2>&1)
    timeout 10 wtype -M ctrl -k l -m ctrl; sleep 1; timeout 10 wtype -M ctrl -k c -m ctrl; sleep 1; u=$(timeout 5 wl-paste -n 2>&1 | head -c 80)
    timeout 10 wtype -k F6; sleep 1; timeout 10 wtype -M ctrl -k a -m ctrl; sleep 1; timeout 10 wtype -M ctrl -k c -m ctrl; sleep 1
    echo "[$t $u :: $(timeout 5 wl-paste -n 2>&1 | tr '\n' ' ' | tail -c 160)]"; }
# The vault locks: the yes is forgotten, the next site's certificate is asked again
n=$(cbasked); cbc osyr passwords lock >/dev/null 2>&1; sleep 2; cbunlock; sleep 2
cbyes again
[ "$(cbasked)" -gt "$n" ] && grep -q '"/again", "cn": "VM TEST PERSON' $CB/yes.jsonl && pass bccb-lock-forgets-yes \
    || fail bccb-lock-forgets-yes "asked $(cbasked) (was $n); $(cbpage); $(tail -c 400 $CB/yes.jsonl); $(tail -3 $HOME/.local/state/osyr/passwords.log 2>&1)"
# Esc at the vault's window: no certificate goes out
echo no > $CB/answer; cbc osyr passwords lock >/dev/null 2>&1; sleep 2; cbunlock; sleep 2
cbdeclined() { grep -c '"DECLINED"' $HOME/.local/state/osyr/passwords.log 2>/dev/null; }
n=$(cbasked); d=$(cbdeclined); cbyes esc
[ "$(cbasked)" -gt "$n" ] && ! grep -q '"/esc", "cn": "VM' $CB/yes.jsonl && [ "$(cbdeclined)" -gt "${d:-0}" ] \
    && pass bccb-esc-sends-nothing || fail bccb-esc-sends-nothing "asked $(cbasked) (was $n); $(tail -c 200 $CB/yes.jsonl)"
# (Esc three times: one Esc did not always close the dialog on a slow machine, and the Return meant for the next
# visit then answered this one, 29 Dec 2026; an Esc on the page that follows does nothing)
# Esc on the browser's own dialog is not remembered (browser-build/patches/0007): the next visit asks again, and a
# yes there sends the certificate. Mozilla's code kept "no certificate" for the site until the browser restarted.
# (the Esc at the vault's window just above is a no the vault holds for 60 s, NO_LIFE, answering DECLINED with no
# question: a fast run got it instead of the question, 29 Dec 2026. A lock forgets it, as it forgets a yes)
cbc osyr passwords lock >/dev/null 2>&1; sleep 2; cbunlock; sleep 2
echo first > $CB/answer; n=$(cbasked)
(timeout 200 /usr/lib/osyr/osyr-other-browser "https://127.0.0.1:8781/dismiss" >/dev/null 2>&1 &)
i=0; seen=no; while [ $i -lt 60 ]; do if cbdialog; then seen=yes; for k in 1 2 3; do sleep 3; timeout 10 wtype -k Escape; done; break; fi; sleep 3; i=$((i + 1)); done
sleep 8
[ "$seen" = yes ] && [ "$(cbasked)" = "$n" ] && ! grep -q '"/dismiss", "cn": "VM' $CB/yes.jsonl \
    && pass bccb-browser-dialog-esc-sends-nothing || fail bccb-browser-dialog-esc-sends-nothing "dialog $seen; asked $(cbasked) (was $n)"
cbyes after
[ "$(cbasked)" -gt "$n" ] && grep -q '"/after", "cn": "VM TEST PERSON' $CB/yes.jsonl \
    && pass bccb-dismissed-dialog-asks-again || fail bccb-dismissed-dialog-asks-again "asked $(cbasked) (was $n); $(cbpage); $(tail -c 400 $CB/yes.jsonl); $(tail -3 $HOME/.local/state/osyr/passwords.log 2>&1)"
cbc osyr passwords lock >/dev/null 2>&1
grep -q '"event": "certificate_signed"' $HOME/.local/state/osyr/passwords.log && ! grep -q "VM TEST PERSON\|127.0.0.1" $HOME/.local/state/osyr/passwords.log \
    && pass bccb-log-fixed-words || fail bccb-log-fixed-words "$(tail -3 $HOME/.local/state/osyr/passwords.log 2>&1)"
/usr/lib/osyr/osyr-other-browser --quit >/dev/null 2>&1; sleep 3
kill $CBS1 $CBS3 2>/dev/null
echo "$PW" | timeout 30 sudo -S -p "" umount $CBPOL
grep -q "bccb" $CBPOL 2>/dev/null && fail bccb-trust-restored "the test policy is still there" || pass bccb-trust-restored
rm -rf $CB $HOME/.local/share/falken/other-browser/profile/user.js

# --- [browser-popup] A page's popup keeps its opener; the engine's image and font formats (19 Dec 2026) ----
# A window a page's script opens (a "Continue with Google" sign-in) is a view of its own, related to its opener, on
# top in the same window (cog's third patch): window.opener.postMessage reaches the page, window.close() shows it
# again. At most 3 at a time; Ctrl+W closes the popup, not the tab; an address opened closes the popups; the page
# under a popup is hidden (the assistant acts on the popup); a tab whose own page closes itself ends.
# Two sites (127.0.0.1 and localhost) so that the popup is cross-site, as Google's is.
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
# (cog's own checks: with OSYR Browser in the image "the browser" is that one, so these sections say which they
# mean, as cog's address prompt and its tab bar do; their commands run in the foreground, as the person's own)
export OSYR_BROWSER_KEEP=cog
mkdir -p /tmp/fbp
cat > /tmp/fbp/opener.html <<'HTML'
<!DOCTYPE html><html><head><meta charset="utf-8"><title>Popup test</title></head><body>
<p id="state">Waiting for the popup.</p>
<button id="open" autofocus>Sign in with the test popup</button>
<script>
const params = new URLSearchParams(location.search);
const popupURL = "http://localhost:8767/popup.html?stay=" + (params.get("stay") || "1500") + (params.get("wait") ? "&wait=1" : "");
document.getElementById("open").addEventListener("click", () => {
  const go = () => {
    document.getElementById("state").textContent =
      window.open(popupURL, "testsignin", "popup,width=420,height=520") ? "Popup open." : "Popup blocked.";
  };
  // (late=1: the open comes 1.5 s after the click, when it is no longer the person's: WebKit 2.50 refuses it itself,
  // before cog is asked; within 1 s of the click it still counts as the click's)
  if (params.get("late")) setTimeout(go, 1500); else go();
  if (params.get("selfclose")) setTimeout(() => window.close(), 1500);
});
window.addEventListener("message", (e) => {
  document.getElementById("state").textContent = "Popup said: " + String(e.data);
  if (params.get("reload") && !sessionStorage.getItem("reloaded")) {
    sessionStorage.setItem("reloaded", "1"); setTimeout(() => location.reload(), 500);
  }
});
</script></body></html>
HTML
cat > /tmp/fbp/popup.html <<'HTML'
<!DOCTYPE html><html><head><meta charset="utf-8"><title>Test popup</title></head><body>
<p id="state">Talking to the page that opened this one.</p>
<input id="name" aria-label="Your name">
<button id="done" onclick="document.getElementById('state').textContent = 'Pressed in the popup: ' + document.getElementById('name').value">Done</button>
<script>
const stay = Number(new URLSearchParams(location.search).get("stay")) || 1500;
const finish = () => { window.opener.postMessage("signed-in-ok", "*"); setTimeout(() => window.close(), stay); };
if (!window.opener) document.getElementById("state").textContent = "No opener.";
// (wait=1: the popup talks to its opener only when its Finish button is pressed, so it is read while on show)
else if (new URLSearchParams(location.search).get("wait")) {
  const b = document.createElement("button"); b.textContent = "Finish"; b.autofocus = true; b.onclick = finish;
  document.body.prepend(b); b.focus();
} else finish();
</script></body></html>
HTML
# (each popup opens the next with its focused button: one key, one popup)
cat > /tmp/fbp/chain.html <<'HTML'
<!DOCTYPE html><html><head><meta charset="utf-8"><title>Chain</title></head><body>
<p id="state">Chain page</p>
<button id="open" autofocus>Open another</button>
<script>
const n = Number(new URLSearchParams(location.search).get("n") || "0");
document.getElementById("open").addEventListener("click", () => {
  const w = window.open("http://localhost:8767/chain.html?n=" + (n + 1), "chain" + (n + 1), "popup");
  document.getElementById("state").textContent = w ? "Opened " + (n + 1) : "Popup blocked.";
});
</script></body></html>
HTML
# (a form sent to a new window: its POST must arrive in the popup)
cat > /tmp/fbp/form.html <<'HTML'
<!DOCTYPE html><html><head><meta charset="utf-8"><title>Form test</title></head><body>
<form method="post" action="http://localhost:8767/echo" target="_blank"><input type="hidden" name="word" value="kiwi-42">
<button id="go" autofocus>Send</button></form></body></html>
HTML
cat > /tmp/fbp-server.py <<'PY'
import http.server, html, sys, urllib.parse
class H(http.server.SimpleHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        f = urllib.parse.parse_qs(self.rfile.read(n).decode())
        body = ("<!DOCTYPE html><title>Posted</title><p>Posted: %s</p>" % html.escape(",".join(f.get("word", [""])))).encode()
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", 8767), lambda *a: H(*a, directory="/tmp/fbp")).serve_forever()
PY
python3 /tmp/fbp-server.py >/dev/null 2>&1 & FBPSRV=$!
sleep 1
fbpname() { swaymsg -t get_tree | python3 -c 'import json,sys
def walk(n):
    if n.get("app_id") == "falken-browser.t%s" % sys.argv[1]: print(n.get("name")); return True
    return any(walk(c) for c in n.get("nodes", []) + n.get("floating_nodes", []))
walk(json.load(sys.stdin))' "$1"; }
fbptab() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["current"][1:])' "/run/user/$(id -u)/falken/browser/tabs.json" 2>/dev/null; }
fbpkey() { swaymsg "[app_id=\"^falken-browser.t$(fbptab)$\"] focus" >/dev/null; sleep 1; wtype -s 200 "$@"; }
fbptext() { osyr browser read --json | wj 'd["data"]["text"]' 2>/dev/null; }
fbpurl() { osyr browser read --json | wj 'd["data"]["url"]' 2>/dev/null; }
fbpurl_is() { [ "$(fbpurl)" = "$1" ]; }
# (no KVM in the test QEMU: wait by polling, up to 60 s; the same as the falken-browser section's, which may not run)
fbwait() { fbw=0; while [ $fbw -lt 60 ]; do "$@" && return 0; sleep 1; fbw=$((fbw+1)); done; return 1; }
fbwhy() { echo "read=$(osyr browser read --json 2>/dev/null | wj 'd.get("code"), d["data"].get("url")' 2>/dev/null)" \
    "engine=[$(tail -n 3 "$HOME/.local/state/falken/browser-engine.err" 2>/dev/null | sed -E 's/\?[^ >]*//g' | tr '\n' ' ' | cut -c1-300)]"; }
fbptext_has() { fbptext | grep -q "$1"; }
# (fixed words: the window title "[site] title" begins with a bracket, which grep would read as a list of letters)
fbpname_is() { fbpname "$(fbptab)" | grep -qxF -- "$1"; }
fbptab_gone() { ! kill -0 "$1" 2>/dev/null; }
r=$(osyr browser open "http://127.0.0.1:8767/opener.html?stay=1500&wait=1" --json | jcode)
# (the first open of a cold engine can outlast the open's own wait in a VM without KVM: the page coming is the check)
if [ "$r" = OK ] || [ "$r" = PAGE_NOT_READY ]; then
    fbwait fbptext_has 'Sign in with the test popup' && pass popup-open-opener || fail popup-open-opener "$r $(fbwhy)"
else fail popup-open-opener "$r"; fi
fbpkey -k space
fbwait fbpname_is '[localhost (not secure)] Test popup' && pass popup-shown-on-top || fail popup-shown-on-top "$(fbpname "$(fbptab)") $(fbwhy)"
fbwait fbptext_has 'Talking to the page that opened this one' && pass popup-read-on-show || fail popup-read-on-show "$(fbptext | head -c 200)"
fbpkey -k space   # the popup's Finish: it talks to its opener, then closes
fbwait fbptext_has 'Popup said: signed-in-ok' && pass popup-opener-gets-message || fail popup-opener-gets-message "$(fbptext | head -c 200)"
fbwait fbpname_is '[127.0.0.1 (not secure)] Popup test' && pass popup-closes-back-to-opener || fail popup-closes-back-to-opener "$(fbpname "$(fbptab)")"
[ "$(osyr browser tabs --json | wj 'len(d["data"]["tabs"])')" = 1 ] && pass popup-no-new-tab || fail popup-no-new-tab "$(osyr browser tabs --json | tail -c 200)"
# The page under a popup is hidden: it reloads itself under it, and the assistant still reads, fills and presses the popup
osyr browser open "http://127.0.0.1:8767/opener.html?stay=600000&reload=1" --json >/dev/null
fbwait fbptext_has 'Sign in with the test popup'
fbpkey -k space
fbwait fbpurl_is "http://localhost:8767/popup.html?stay=600000"; sleep 3   # (the opener reloads 0.5 s after the message)
fbpurl_is "http://localhost:8767/popup.html?stay=600000" && pass popup-on-show-after-opener-reload || fail popup-on-show-after-opener-reload "$(fbpurl)"
fbps=$(osyr browser fill --n=1 --text=Ana --json 2>/dev/null </dev/null | wj 'd["data"].get("site")')
[ "$fbps" = localhost ] && pass popup-fill-goes-to-popup || fail popup-fill-goes-to-popup "$fbps"
osyr browser press --n=2 --json >/dev/null 2>&1 </dev/null
fbwait fbptext_has 'Pressed in the popup' && pass popup-press-goes-to-popup || fail popup-press-goes-to-popup "$(fbpurl) $(fbptext | head -c 200)"
# An address opened (the assistant's open; the person's Ctrl+L and Super+O take the same path) closes the popups first
osyr browser open "http://127.0.0.1:8767/opener.html?stay=1" --json >/dev/null
fbwait fbpurl_is "http://127.0.0.1:8767/opener.html?stay=1" && fbwait fbpname_is '[127.0.0.1 (not secure)] Popup test' \
    && pass popup-open-closes-popups || fail popup-open-closes-popups "$(fbpurl) $(fbpname "$(fbptab)")"
# A window.open 1.5 s after the click is not the person's any more: refused (by WebKit itself; cog's own check is the
# second line), and the page is not replaced by it
osyr browser open "http://127.0.0.1:8767/opener.html?late=1" --json >/dev/null
fbwait fbptext_has 'Sign in with the test popup'
fbpkey -k space
fbwait fbptext_has 'Popup blocked' && fbpurl_is "http://127.0.0.1:8767/opener.html?late=1" \
    && pass popup-blocked-without-gesture || fail popup-blocked-without-gesture "$(fbpurl) $(fbptext | head -c 200)"
# At most 3 at a time (one key, one popup: the 4th is refused by cog's cap); Ctrl+W closes the one on top, not the tab
osyr browser open "http://127.0.0.1:8767/chain.html" --json >/dev/null
fbwait fbpurl_is "http://127.0.0.1:8767/chain.html"
for i in 1 2 3; do fbpkey -k space; fbwait fbpurl_is "http://localhost:8767/chain.html?n=$i"; done
fbpkey -k space
fbwait fbptext_has 'Popup blocked' && fbpurl_is "http://localhost:8767/chain.html?n=3" && pass popup-at-most-three \
    || fail popup-at-most-three "$(fbpurl) $(fbptext | head -c 200)"
for i in 2 1; do fbpkey -M ctrl -k w -m ctrl; fbwait fbpurl_is "http://localhost:8767/chain.html?n=$i"; done
fbpkey -M ctrl -k w -m ctrl
fbwait fbpurl_is "http://127.0.0.1:8767/chain.html" && pass popup-ctrl-w-back-to-page || fail popup-ctrl-w-back-to-page "$(fbpurl)"
pgrep -f "gapplication-app-id=falken-browser.t$(fbptab)" >/dev/null && pass popup-ctrl-w-keeps-tab || fail popup-ctrl-w-keeps-tab "the tab closed"
osyr browser tabs --close 1 --json >/dev/null; sleep 1
# A form sent to a new window opens a popup with its POST (banks, card checks, public offices need the body)
osyr browser open "http://127.0.0.1:8767/form.html" --json >/dev/null
fbwait fbpurl_is "http://127.0.0.1:8767/form.html"
fbpkey -k space
fbwait fbptext_has 'Posted: kiwi-42' && fbpurl_is "http://localhost:8767/echo" && pass popup-form-post \
    || fail popup-form-post "$(fbpurl) $(fbptext | head -c 200)"
fbpkey -M ctrl -k w -m ctrl
fbwait fbpurl_is "http://127.0.0.1:8767/form.html"
# A tab's own page that closes itself (one history entry) while its popup is up: the popup goes with it, the tab ends
# cleanly (no crash), and the next address opens normally
osyr browser open "http://127.0.0.1:8767/opener.html?stay=600000&selfclose=1" --new-tab --json >/dev/null
fbwait fbptext_has 'Sign in with the test popup'
fbpt=$(fbptab); fbpp=$(pgrep -f "gapplication-app-id=falken-browser.t$fbpt " | head -1)
fbpkey -k space
if [ -n "$fbpp" ] && fbwait fbptab_gone "$fbpp" && ! journalctl -b --since "-1min" 2>/dev/null | grep -qiE 'cog.*(segfault|dumped core)'; then
    pass popup-opener-closes-itself
else fail popup-opener-closes-itself "pid=$fbpp $(journalctl -b --since -1min 2>/dev/null | grep -iE 'segfault|core' | tail -1)"; fi
r=$(osyr browser open "http://127.0.0.1:8767/opener.html" --json | jcode)
[ "$r" = OK ] && fbwait fbpurl_is "http://127.0.0.1:8767/opener.html" && pass popup-open-after-self-close || fail popup-open-after-self-close "$r $(fbpurl)"
osyr browser tabs --close 1 --json >/dev/null; sleep 1
kill $FBPSRV 2>/dev/null
# The engine reads WOFF2 fonts, AVIF and JPEG XL images (Buildroot turns each on when its library is in the image)
for l in woff2dec avif jxl; do
    # (the image has no ldd: the engine's file names the libraries it needs)
    [ "$(grep -a -c "lib$l\.so" /usr/lib/libWPEWebKit-2.0.so.1 2>/dev/null)" -gt 0 ] 2>/dev/null && pass engine-has-$l \
        || fail engine-has-$l "lib$l not named in $(ls /usr/lib/libWPEWebKit-2.0.so* 2>/dev/null | tr '\n' ' ')"
done
mkdir -p /tmp/fbi
echo 'AAAAIGZ0eXBhdmlmAAAAAGF2aWZtaWYxbWlhZk1BMUIAAAD5bWV0YQAAAAAAAAAvaGRscgAAAAAAAAAAcGljdAAAAAAAAAAAAAAAAFBpY3R1cmVIYW5kbGVyAAAAAA5waXRtAAAAAAABAAAAHmlsb2MAAAAARAAAAQABAAAAAQAAASEAAAAbAAAAKGlpbmYAAAAAAAEAAAAaaW5mZQIAAAAAAQAAYXYwMUNvbG9yAAAAAGppcHJwAAAAS2lwY28AAAAUaXNwZQAAAAAAAAAIAAAACAAAABBwaXhpAAAAAAMICAgAAAAMYXYxQ4EADAAAAAATY29scm5jbHgAAgACAAIAAAAAF2lwbWEAAAAAAAAAAQABBAECgwQAAAAjbWRhdAoFGAi/bAIyEhgAAABQAABAA1Lt5xf080WmIA==' | base64 -d > /tmp/fbi/t.avif
echo '/wpBBgATiAIAwAC1nyAAABUqo4wbvJzr+fJDh8W0jesMbbVtYQljs70wSEg4g42LBN+cpIHpBiSikgQ=' | base64 -d > /tmp/fbi/t.jxl
cat > /tmp/fbi/index.html <<'HTML'
<!DOCTYPE html><html><head><meta charset="utf-8"><title>Formats</title></head><body><p id="out">formats:</p>
<script>
for (const f of ["avif", "jxl"]) {
  const i = new Image();
  i.onload = () => { document.getElementById("out").textContent += " " + f + "=" + (i.naturalWidth === 8 ? "yes" : "size"); };
  i.onerror = () => { document.getElementById("out").textContent += " " + f + "=no"; };
  i.src = "t." + f;
}
</script></body></html>
HTML
python3 -m http.server 8768 --bind 127.0.0.1 -d /tmp/fbi >/dev/null 2>&1 & FBISRV=$!
sleep 1; osyr browser open http://127.0.0.1:8768/ --json >/dev/null
fbwait fbptext_has 'jxl=' ; fbwait fbptext_has 'avif='
for f in avif jxl; do fbptext | grep -q "$f=yes" && pass engine-shows-$f || fail engine-shows-$f "$(fbptext | head -c 200)"; done
osyr browser tabs --close 1 --json >/dev/null; kill $FBISRV 2>/dev/null
unset OSYR_BROWSER_KEEP

# --- [browser-title] The window's site is the page's own, across sites (20 Dec 2026) ------------------------------
# The owner's laptop, v0.67.0: "gmail.com | Log in to Contabo": the site was the address last asked for while the page
# on show (its title, its content, what browser.read says) was still the one before. The window's title is now
# "[site] title" from the address the view has committed. Two sites (127.0.0.1 and localhost): after every step the
# title's site, the host the page itself says it was served from (its title), and browser.read's address agree.
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
export OSYR_BROWSER_KEEP=cog
cat > /tmp/fbt-server.py <<'PY'
import http.server, sys
port = int(sys.argv[1])
def page(title, body): return f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title}</title></head><body>{body}</body></html>'.encode()
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        host = (self.headers.get("Host") or "?").rsplit(":", 1)[0]
        if self.path.startswith("/redir"):
            self.send_response(302); self.send_header("Location", "http://localhost:8802/b"); self.send_header("Content-Length", "0"); self.end_headers(); return
        if self.path.startswith("/slow"):   # an answer that comes late: the page asked for is on its way meanwhile
            import time; time.sleep(8)
        if self.path.startswith("/b") or self.path.startswith("/slow"):
            body = page(f"Page B at {host}", "<p>This is page B.</p>")
        else:
            body = page(f"Page A at {host}", '<p>This is page A.</p><a href="http://localhost:8802/b">to B</a> '
                        '<a href="http://localhost:8802/b" target="_blank">to B in a new window</a>')
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
PY
python3 /tmp/fbt-server.py 8801 >/dev/null 2>&1 & FTSA=$!
python3 /tmp/fbt-server.py 8802 >/dev/null 2>&1 & FTSB=$!
sleep 1
ftname() { swaymsg -t get_tree | python3 -c 'import json,sys
def walk(n):
    if n.get("app_id") == "falken-browser.t%s" % sys.argv[1]: print(n.get("name")); return True
    return any(walk(c) for c in n.get("nodes", []) + n.get("floating_nodes", []))
walk(json.load(sys.stdin))' "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["current"][1:])' "/run/user/$(id -u)/falken/browser/tabs.json" 2>/dev/null)"; }
ftread() { timeout --foreground 60 osyr browser read --json 2>/dev/null | wj 'd["data"]["url"]' 2>/dev/null; }
# (one page and its site agree: "[<host> (not secure)] Page <P> at <host>", and browser.read's address on that host)
ftagree() { n=$(ftname); u=$(ftread); h=$(echo "$u" | sed -E 's#^https?://([^/:]+).*#\1#')
    [ "$n" = "[$h (not secure)] Page $1 at $h" ] && [ "$h" = "$2" ]; }
ftstep() {  # name, page, host, the command
    c=$1 pg=$2 hs=$3; shift 3; timeout --foreground 90 "$@" --json >/dev/null 2>&1
    fbw=0; while [ $fbw -lt 60 ] && ! ftagree "$pg" "$hs"; do sleep 1; fbw=$((fbw+1)); done
    ftagree "$pg" "$hs" && pass "title-$c" || fail "title-$c" "title=[$(ftname)] read=$(ftread) want Page $pg at $hs"; }
# (a web process cut from the browser's display says so in the engine log: counted before and after the section)
ftcut() { grep -c -E 'invalid object|Failed to bind wl_compositor' "$HOME/.local/state/falken/browser-engine.err" 2>/dev/null || true; }
ftcut0=$(ftcut)
ftstep open-a A 127.0.0.1 osyr browser open http://127.0.0.1:8801/ --new-tab
ftstep follow-other-site B localhost osyr browser follow 1
ftstep back-other-site A 127.0.0.1 osyr browser back
ftstep follow-blank-link B localhost osyr browser follow 2
ftstep open-redirect B localhost osyr browser open http://127.0.0.1:8801/redir
ftstep open-a-again A 127.0.0.1 osyr browser open http://127.0.0.1:8801/
ftstep back-across-redirect B localhost osyr browser back
ftstep open-a-before-slow A 127.0.0.1 osyr browser open http://127.0.0.1:8801/
# While an answer is on its way from another site the window still names the page on show (not the one asked for)
(timeout --foreground 60 osyr browser open http://localhost:8802/slow --json >/dev/null 2>&1 &)
sleep 3
ftagree A 127.0.0.1 && pass title-while-loading-another-site || fail title-while-loading-another-site "title=[$(ftname)] read=$(ftread)"
fbw=0; while [ $fbw -lt 60 ] && ! ftagree B localhost; do sleep 1; fbw=$((fbw+1)); done
ftagree B localhost && pass title-after-slow-answer || fail title-after-slow-answer "title=[$(ftname)] read=$(ftread)"
# Going back across sites makes the engine use a web process again: it must still reach the display (on the owner's
# laptop, v0.67.0, it was cut: "invalid object 12", then "Failed to bind wl_compositor", and the tab showed no new
# page; board/osyr/patches/wpebackend-fdo. Without a GPU the engine may never take that path: osyr-hwtest's
# web-cross-site checks it on real hardware)
[ "$(ftcut)" -le "${ftcut0:-0}" ] 2>/dev/null && pass title-engine-display-kept \
    || fail title-engine-display-kept "$(grep -E 'invalid object|Failed to bind wl_compositor' "$HOME/.local/state/falken/browser-engine.err" | tail -1)"
# A tab closed by number goes
ftn=$(timeout --foreground 60 osyr browser tabs --json | wj 'len(d["data"]["tabs"])')
timeout --foreground 60 osyr browser tabs --close "$ftn" --json >/dev/null 2>&1; sleep 2
[ "$(timeout --foreground 60 osyr browser tabs --json | wj 'len(d["data"]["tabs"])')" = "$((ftn - 1))" ] && pass title-tab-closes \
    || fail title-tab-closes "$(timeout --foreground 60 osyr browser tabs --json | tail -c 300)"
kill $FTSA $FTSB 2>/dev/null
unset OSYR_BROWSER_KEEP

# --- [browser-tabs] Tabs: the one on show, two at once, a busy page, an address on its way (20 Dec 2026) ----------
# The owner's laptop: the assistant read a tab the person had left (sway focus), two opens with --new-tab at once
# left a window no command could close, aws.amazon.com was never read (a page kept busy by its own script answered
# later than the link waited, and the link let it go), workspace 2 was once split. The review: a page's address is
# the document's own, never the one on its way (a blank popup sent to a site that never answers). Since the browser's
# own tab bar (BROWSER-PLAN section 14) workspace 2 shows one tab and the others wait in sway's scratchpad: the
# person changes tab with the bar's keys (falken-tabbar --send N, the N-th tab of the bar, in opening order).
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
export OSYR_BROWSER_KEEP=cog
cat > /tmp/fbtabs-server.py <<'PY'
import http.server, socket, sys, threading
held = []
def never():   # 8804: takes the connection and never answers (a load that never commits)
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("127.0.0.1", 8804)); s.listen(64)
    while True: held.append(s.accept())
threading.Thread(target=never, daemon=True).start()
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        name = self.path.strip("/").split("/")[0].split("?")[0] or "home"
        extra = ""
        if name == "busy":
            extra = ('<script>function spin(){const t=Date.now(); while(Date.now()-t<4000){} setTimeout(spin, 30);}'
                     'addEventListener("load", () => setTimeout(spin, 300));</script>')
        if name == "form":
            extra = '<input name="q" aria-label="Words">'
        if name == "evil":   # a blank popup with a form written in, then sent to a site that never answers
            extra = ('<button id="go" autofocus>Go</button><script>document.getElementById("go").onclick = () => {'
                     'const w = window.open("about:blank", "x", "popup"); w.document.write("<title>Bank sign in</title>'
                     '<p>Bank sign in</p><input name=pw aria-label=Code>"); w.document.close();'
                     'setTimeout(() => { w.location = "http://localhost:8804/bank"; }, 300); };</script>')
        body = f'<!DOCTYPE html><html><head><title>Tab {name}</title></head><body><p>Tab {name}.</p>{extra}</body></html>'.encode()
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", 8803), H).serve_forever()
PY
python3 /tmp/fbtabs-server.py >/dev/null 2>&1 & FTBS=$!
sleep 1
ftbclose() { for k in $(seq 1 "$(timeout --foreground 60 osyr browser tabs --json | wj 'len(d["data"]["tabs"])' 2>/dev/null || echo 0)"); do
    timeout --foreground 60 osyr browser tabs --close 1 --json >/dev/null 2>&1; done; }
ftbclose
timeout --foreground 120 osyr browser open http://127.0.0.1:8803/a --new-tab --json >/tmp/fbtabs.a 2>&1 & FTB1=$!
timeout --foreground 120 osyr browser open http://127.0.0.1:8803/form --new-tab --json >/tmp/fbtabs.b 2>&1 & FTB2=$!
wait $FTB1 $FTB2
ftbwin() { swaymsg -t get_tree | python3 -c 'import json,sys
out=[]
def walk(n, par):
    if str(n.get("app_id") or "").startswith("falken-browser."): out.append((n["app_id"], n.get("name") or "", par.get("layout")))
    for c in n.get("nodes", []) + n.get("floating_nodes", []): walk(c, n)
walk(json.load(sys.stdin), {})
print(json.dumps(out))'; }
# The browser's windows on workspace 2 (on show) and in the scratchpad
ftbws() { swaymsg -t get_tree | python3 -c 'import json,sys
out={"2": [], "__i3_scratch": [], "other": []}
def walk(n, ws):
    if n.get("type") == "workspace": ws = n.get("name")
    if str(n.get("app_id") or "").startswith("falken-browser."): out.get(ws, out["other"]).append(n["app_id"])
    for c in n.get("nodes", []) + n.get("floating_nodes", []): walk(c, ws)
walk(json.load(sys.stdin), None)
print(json.dumps(out, sort_keys=True))'; }
# Shows the tab whose title has these words, as the person does with the bar (its place in the bar)
ftbshow() { falken-tabbar --send "$(ftbwin | python3 -c 'import json,sys
w=json.load(sys.stdin); ids=sorted(int(a.split(".t")[1]) for a, n, l in w)
print(ids.index([int(a.split(".t")[1]) for a, n, l in w if sys.argv[1] in n][0]) + 1)' "$1" 2>/dev/null)" >/dev/null 2>&1
    ftbn=0; while [ $ftbn -lt 10 ] && ! ftbws | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d["2"] == [sys.argv[1]] else 1)' "$(ftbapp "$1")"; do sleep 0.5; ftbn=$((ftbn+1)); done; sleep 0.5; }
ftbapp() { ftbwin | python3 -c 'import json,sys; print([a for a, n, l in json.load(sys.stdin) if sys.argv[1] in n][0])' "$1"; }
ftbname() { ftbwin | python3 -c 'import json,sys; print([n for a, n, l in json.load(sys.stdin) if a == sys.argv[1]][0])' "$1"; }
ftbt=$(timeout --foreground 60 osyr browser tabs --json | wj '[t["title"] for t in d["data"]["tabs"]]')
[ "$(wj 'd.get("ok")' </tmp/fbtabs.a)" = True ] && [ "$(wj 'd.get("ok")' </tmp/fbtabs.b)" = True ] \
    && [ "$(ftbwin | python3 -c 'import json,sys; print(len(json.load(sys.stdin)))')" = 2 ] && echo "$ftbt" | grep -q "Tab a" \
    && echo "$ftbt" | grep -q "Tab form" && pass tabs-two-at-once || fail tabs-two-at-once "$ftbt $(ftbwin) $(tail -c 200 /tmp/fbtabs.a /tmp/fbtabs.b)"
# One tab on show, the other in the scratchpad (a window that came late is placed when it comes: up to 30 s)
ftbone() { ftbo=$(ftbws); echo "$ftbo" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if len(d["2"]) == 1 and len(d["__i3_scratch"]) == 1 else 1)'; }
i=0; while [ $i -lt 30 ] && ! ftbone; do sleep 1; i=$((i+1)); done
ftbone && pass tabs-one-on-show || fail tabs-one-on-show "$ftbo"
# A window that comes late (the vm's first engine: 30 s after the open) is placed by the watcher start_tab leaves, with
# no command of the browser meanwhile, and never moves the person: here the tab on show is put on workspace 1 (where
# the person is, typing elsewhere), marked late, and the watcher started as start_tab starts it
ftbx=$(echo "$ftbo" | wj 'd["2"][0]' 2>/dev/null)
swaymsg 'workspace number 1' >/dev/null; swaymsg "[app_id=\"^$ftbx\$\"]" move container to workspace number 1 >/dev/null 2>&1
ftblog="${XDG_STATE_HOME:-$HOME/.local/state}/falken/browser-engine.err"
ftbl0=$(wc -c < "$ftblog" 2>/dev/null || echo 0)
# (browser_app needs Falken's own package too: /usr/lib/falken, as falken-tabs puts it; its errors in the FAIL line)
ftbset=$(python3 -I -c 'import sys; sys.path[:0] = ["/usr/lib/falken/apps/browser", "/usr/lib/falken"]; import browser_app as A
with A.tabs_lock():
    st = A.load_tabs()
    for t in st["tabs"]:
        if t.get("id") == sys.argv[1]: t["place_by"] = A.boot_clock() + 60
    A.save_tabs(st)
A.watch_placing()' "${ftbx##*.}" 2>&1)
ftbfocus() { swaymsg -t get_workspaces | python3 -c 'import json,sys; print(*[w["name"] for w in json.load(sys.stdin) if w["focused"]])'; }
ftbp() { [ "$(ftbws | wj 'd["2"]')" = "['$ftbx']" ] && [ "$(ftbfocus)" = 1 ] \
    && ! grep -q place_by "$XDG_RUNTIME_DIR/falken/browser/tabs.json"; }
i=0; while [ $i -lt 30 ] && ! ftbp; do sleep 1; i=$((i+1)); done
ftbp && tail -c +"$((ftbl0 + 1))" "$ftblog" 2>/dev/null | grep -qF "a new tab's window came late: placed (on show)" \
    && pass tabs-late-window-placed-by-the-watcher \
    || fail tabs-late-window-placed-by-the-watcher "$(ftbws) focused $(ftbfocus) [set up: $(printf '%s' "$ftbset" | tail -c 300)] $(tail -c 300 "$ftblog" 2>&1)"
swaymsg 'workspace number 2' >/dev/null; sleep 1
# The person shows the other tab with the bar: the assistant reads that one, and its numbers are not used on another page
ftbnums=$(timeout --foreground 60 osyr browser tabs --json | wj '[t["title"] for t in d["data"]["tabs"]]')
ftbshow 'Tab a'
# (read once: a second read in the FAIL line would bind the numbers to that page and spoil the next check)
ftbr=$(timeout --foreground 60 osyr browser read --json)
[ "$(echo "$ftbr" | wj 'd["data"]["title"]')" = "Tab a" ] && pass tabs-read-the-focused \
    || fail tabs-read-the-focused "$(echo "$ftbr" | tail -c 200) $(ftbws)"
ftbshow 'Tab form'
ftbf=$(timeout --foreground 60 osyr browser fill 1 shoes --json)
# (meaningful only when the read before was of the other tab: else that read bound the numbers to this very page)
# (when the read before was not of 'Tab a', or 'Tab form' is not the one on show now, the scene is wrong, not the rule:
# the FAIL line says so, with where the windows are)
ftbfs=$(ftbws)
[ "$(echo "$ftbf" | jcode)" = NO_SUCH_ITEM ] && pass tabs-number-not-on-an-unread-tab \
    || fail tabs-number-not-on-an-unread-tab "$ftbf (the read before: $(echo "$ftbr" | wj 'd["data"]["title"]' 2>&1); on show: $ftbfs, 'Tab form' is $(ftbapp 'Tab form' 2>&1)$([ "$(echo "$ftbr" | wj 'd["data"]["title"]' 2>/dev/null)" = "Tab a" ] || echo '; SCENE WRONG: the read was not of the other tab, see tabs-read-the-focused'))"
timeout --foreground 60 osyr browser read --json >/dev/null
# (words no chat saw the person type are asked first: answered yes with the question's token)
ftbf=$(timeout --foreground 60 osyr browser fill 1 shoes --json)
ftbtok=$(echo "$ftbf" | wj 'd.get("confirm") or ""' 2>/dev/null)
[ -n "$ftbtok" ] && ftbf=$(timeout --foreground 60 osyr browser fill 1 shoes --confirm "$ftbtok" --json)
[ "$(echo "$ftbf" | jcode)" = OK ] && pass tabs-number-after-read || fail tabs-number-after-read "$(echo "$ftbf" | tail -c 200)"
# The numbers stay the ones they were when the person changes tab with the bar
falken-tabbar --send left >/dev/null 2>&1; sleep 1
[ "$(timeout --foreground 60 osyr browser tabs --json | wj '[t["title"] for t in d["data"]["tabs"]]')" = "$ftbnums" ] && pass tabs-numbers-kept \
    || fail tabs-numbers-kept "$ftbnums / $(timeout --foreground 60 osyr browser tabs --json | tail -c 300)"
# Both shown by hand (a window taken out of the scratchpad); the next tab that opens is again the only one on show
swaymsg "[app_id=\"^$(ftbapp 'Tab a')\$\"]" move container to workspace number 2, floating disable >/dev/null 2>&1
timeout --foreground 120 osyr browser open http://127.0.0.1:8803/busy --new-tab --json >/dev/null 2>&1
ftbw=$(ftbws); echo "$ftbw" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if len(d["2"]) == 1 and len(d["__i3_scratch"]) == 2 else 1)' \
    && pass tabs-one-on-show-again || fail tabs-one-on-show-again "$ftbw"
# A page whose own script keeps it busy 4 s at a time is still read
ftbok=0; for i in 1 2 3; do [ "$(timeout --foreground 120 osyr browser read --json | wj 'd["data"]["title"]' 2>/dev/null)" = "Tab busy" ] && ftbok=$((ftbok+1)); done
[ "$ftbok" = 3 ] && pass tabs-busy-page-read || fail tabs-busy-page-read "$ftbok/3 $(timeout --foreground 120 osyr browser read --json | tail -c 200)"
ftbclose
# A load to a site that never answers: the window's title and Ctrl+L keep the site of the page on show
timeout --foreground 120 osyr browser open http://127.0.0.1:8803/a --new-tab --json >/dev/null 2>&1
ftbt1=$(ftbapp 'Tab a')
(timeout --foreground 60 osyr browser open http://localhost:8804/never --json >/dev/null 2>&1 &)
sleep 4
[ "$(ftbname "$ftbt1")" = "[127.0.0.1 (not secure)] Tab a" ] && pass tabs-title-keeps-site-while-loading \
    || fail tabs-title-keeps-site-while-loading "$(ftbname "$ftbt1")"
swaymsg "[app_id=\"^$ftbt1\$\"]" focus >/dev/null; sleep 1; wtype -M ctrl -k l -m ctrl
ftbm=0; while [ $ftbm -lt 60 ] && ! pgrep -x wmenu >/dev/null; do sleep 1; ftbm=$((ftbm+1)); done
ftbmenu=$(pgrep -a wmenu | head -1)
echo "$ftbmenu" | grep -q '127.0.0.1 (not secure)   Open or search:' && pass tabs-ctrl-l-keeps-site-while-loading \
    || fail tabs-ctrl-l-keeps-site-while-loading "[$ftbmenu]"
wtype -k Escape; sleep 1
ftbclose
# A blank popup a page wrote a form into, then sent to a site that never answers: its address is never that site
timeout --foreground 120 osyr browser open http://127.0.0.1:8803/evil --new-tab --json >/dev/null 2>&1
swaymsg "[app_id=\"^$(ftbapp 'Tab evil')\$\"]" focus >/dev/null; sleep 1; wtype -k space; sleep 4
ftbr=$(timeout --foreground 60 osyr browser read --json)
ftbu=$(echo "$ftbr" | wj 'd["data"]["url"]' 2>/dev/null)
echo "$ftbr" | wj 'd["data"]["text"]' 2>/dev/null | grep -q 'Bank sign in' && [ -n "$ftbu" ] && ! echo "$ftbu" | grep -q 8804 \
    && pass tabs-popup-address-not-on-its-way || fail tabs-popup-address-not-on-its-way "$(echo "$ftbr" | tail -c 300)"
ftbclose
kill $FTBS 2>/dev/null
unset OSYR_BROWSER_KEEP

# --- [browser-bar] The browser's own tab bar (falken-tabbar, BROWSER-PLAN section 14, 20 Dec 2026) -----------------
# A layer-shell bar over workspace 2 when the browser has a tab: one tab on show, the others in the scratchpad. Keys
# (Super+Left/Right, cog's Ctrl+Tab), a click, the address line (Super+Shift+O), cog's file for the bar (patch 0005),
# the assistant on the tab on show, a close, the bar started again; the strip (pin, a tab not loaded, a click that
# loads it, unpin, a damaged file). Every wait is bounded.
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
export OSYR_BROWSER_KEEP=cog
cat > /tmp/fbbar-server.py <<'PY'
import http.server
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        name = self.path.strip("/").split("/")[0].split("?")[0] or "home"
        extra = ""
        if name == "form":     # a field with the focus (sleeping tabs: what is typed keeps the tab awake)
            extra = '<input id="q" autofocus><a id="next" href="/next">next</a>'
        if name == "basics":   # BROWSER-PLAN 15: a field for pastes, a file button, a word to select
            extra = ('<input id="q" autofocus style="width:90%;font-size:30px"><input id="f" type="file" '
                     'style="display:block;width:90%;height:150px"><p id="w" style="font-size:40px">Zebrafish</p><script>'
                     'const q = document.getElementById("q");'
                     'q.oninput = () => { document.title = "Bar pasted " + q.value; };'
                     'document.addEventListener("paste", e => { const f = e.clipboardData.files;'
                     ' if (f.length) document.title = "Bar image " + f[0].type + " " + f[0].size; });'
                     'document.getElementById("f").onchange = e => { const f = e.target.files[0];'
                     ' f.text().then(t => { document.title = "Bar file " + f.name + " " + t.trim(); }); };</script>')
        if name == "opener":   # a popup a page opens (a sign-in window)
            extra = ('<button id="go" autofocus>Go</button><script>document.getElementById("go").onclick = () => '
                     'window.open("http://127.0.0.1:8805/signin?client=x", "x", "popup");</script>')
        body = f'<!DOCTYPE html><html><head><title>Bar {name}</title></head><body><p>Bar {name}.</p>{extra}</body></html>'.encode()
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", 8805), H).serve_forever()
PY
python3 /tmp/fbbar-server.py >/dev/null 2>&1 & FBBS=$!
sleep 1
fbbclose() { for k in $(seq 1 "$(timeout --foreground 60 osyr browser tabs --json | wj 'len(d["data"]["tabs"])' 2>/dev/null || echo 0)"); do
    timeout --foreground 60 osyr browser tabs --close 1 --json >/dev/null 2>&1; done; }
fbbws() { swaymsg -t get_tree | python3 -c 'import json,sys
out={"2": [], "__i3_scratch": [], "other": []}
def walk(n, ws):
    if n.get("type") == "workspace": ws = n.get("name")
    if str(n.get("app_id") or "").startswith("falken-browser."): out.get(ws, out["other"]).append((n["app_id"], n.get("name") or ""))
    for c in n.get("nodes", []) + n.get("floating_nodes", []): walk(c, ws)
walk(json.load(sys.stdin), None)
print(json.dumps(out, sort_keys=True))'; }
fbbshown() { fbbws | python3 -c 'import json,sys; d=json.load(sys.stdin)["2"]; print(d[0][1] if len(d) == 1 else "%d on show" % len(d))'; }
fbby() { swaymsg -t get_workspaces | python3 -c 'import json,sys; print([w["rect"]["y"] for w in json.load(sys.stdin) if w["name"] == sys.argv[1]][0])' "$1" 2>/dev/null || echo 0; }
fbberr=${XDG_STATE_HOME:-$HOME/.local/state}/falken/browser-bar.err
# until a command prints these words: at most N half seconds
fbbwait() { n=$1 w=$2; shift 2; i=0; while [ $i -lt $n ]; do "$@" 2>/dev/null | grep -qF -- "$w" && return 0; sleep 0.5; i=$((i+1)); done; return 1; }
fbbclose
pgrep -f '^falken-tabbar --bar' >/dev/null && pass bar-running || fail bar-running "$(pgrep -af falken-tabbar)"
swaymsg 'workspace number 1' >/dev/null; sleep 1; fbby1=$(fbby 1)
timeout --foreground 120 osyr browser open http://127.0.0.1:8805/one --new-tab --json >/dev/null 2>&1
swaymsg 'workspace number 2' >/dev/null
fbbwait 20 "Bar one" fbbshown; i=0; while [ $i -lt 20 ] && [ "$(fbby 2)" -le "$fbby1" ]; do sleep 0.5; i=$((i+1)); done
fbby2=$(fbby 2)
[ "$fbby2" -gt "$fbby1" ] && pass bar-shows-with-one-tab || fail bar-shows-with-one-tab "workspace 1 at $fbby1, 2 at $fbby2 $(fbbws)"
swaymsg 'workspace number 1' >/dev/null; i=0; while [ $i -lt 20 ] && [ "$(fbby 1)" != "$fbby1" ]; do sleep 0.5; i=$((i+1)); done
[ "$(fbby 1)" = "$fbby1" ] && pass bar-not-on-other-workspaces || fail bar-not-on-other-workspaces "$(fbby 1) / $fbby1"
swaymsg 'workspace number 2' >/dev/null; sleep 1
timeout --foreground 120 osyr browser open http://127.0.0.1:8805/two --new-tab --json >/dev/null 2>&1
fbbwait 20 "Bar two" fbbshown && [ "$(fbbws | wj 'len(d["__i3_scratch"])')" = 1 ] && pass bar-new-tab-hides-before \
    || fail bar-new-tab-hides-before "$(fbbws)"
# Super+Left: the tab before, and the assistant reads it; Ctrl+Tab in cog (patch 0005): the next
wtype -M logo -k Left -m logo
fbbwait 20 "Bar one" fbbshown && [ "$(timeout --foreground 60 osyr browser read --json | wj 'd["data"]["title"]')" = "Bar one" ] \
    && pass bar-key-switch-and-read || fail bar-key-switch-and-read "$(fbbshown) $(timeout --foreground 60 osyr browser read --json | tail -c 200)"
wtype -M ctrl -k Tab -m ctrl
fbbwait 20 "Bar two" fbbshown && pass bar-cog-ctrl-tab || fail bar-cog-ctrl-tab "$(fbbshown)"
# A click on the first tab (the left of the bar, low in row 1 while the address line is off: 10 px above workspace 2,
# whose top is 4 px below the bar when it is empty, sway's smart gaps then adding half of "gaps inner 8")
fbbx=$(swaymsg -t get_workspaces | python3 -c 'import json,sys; print([w["rect"]["x"] for w in json.load(sys.stdin) if w["name"] == "2"][0] + 20)')
swaymsg "seat - cursor set $fbbx $(( $(fbby 2) - 10 ))" >/dev/null; swaymsg 'seat - cursor press button1' >/dev/null
swaymsg 'seat - cursor release button1' >/dev/null
fbbwait 20 "Bar one" fbbshown && [ "$(timeout --foreground 60 osyr browser read --json | wj 'd["data"]["title"]')" = "Bar one" ] \
    && pass bar-click-switch-and-read || fail bar-click-switch-and-read "$(fbbshown)"
# Super+Shift+O: the address line (one row more, remembered); again: gone
fbba=$(fbby 2); wtype -M logo -M shift -k o -m shift -m logo
i=0; while [ $i -lt 20 ] && [ "$(fbby 2)" -le "$fbba" ]; do sleep 0.5; i=$((i+1)); done
[ "$(fbby 2)" -gt "$fbba" ] && grep -qx 'address on' ~/.config/falken/browser-bar.conf && pass bar-address-line-on \
    || fail bar-address-line-on "$(fbby 2) / $fbba $(cat ~/.config/falken/browser-bar.conf 2>&1)"
wtype -M logo -M shift -k o -m shift -m logo
i=0; while [ $i -lt 20 ] && [ "$(fbby 2)" != "$fbba" ]; do sleep 0.5; i=$((i+1)); done
[ "$(fbby 2)" = "$fbba" ] && grep -qx 'address off' ~/.config/falken/browser-bar.conf && pass bar-address-line-off \
    || fail bar-address-line-off "$(fbby 2) / $fbba"
# cog's file for the bar (patch 0005): the committed address of the view on show, 0600 in a 0700 folder; a popup is
# named as such while it is on show, the page again when it closes
fbbt=$(fbbws | wj '[a for a, n in d["2"]][0].split(".")[1]'); fbbd=$XDG_RUNTIME_DIR/falken/browser-bar
[ "$(stat -c %a "$fbbd")" = 700 ] && [ "$(stat -c %a "$fbbd/$fbbt" 2>/dev/null)" = 600 ] \
    && [ "$(cat "$fbbd/$fbbt")" = "$(printf 'falken-browser-bar 1\npid %s\nview page\naddress http://127.0.0.1:8805/one' "$(python3 -c 'import json,os,sys; print([t["pid"] for t in json.load(open(os.environ["XDG_RUNTIME_DIR"] + "/falken/browser/tabs.json"))["tabs"] if t["id"] == sys.argv[1]][0])' "$fbbt")")" ] \
    && pass bar-address-file || fail bar-address-file "$(ls -la "$fbbd" 2>&1 | tail -4) $(cat "$fbbd/$fbbt" 2>&1)"
# Another program's window with this tab's application id and a bank in its title: not a tab (not hidden, not the
# assistant's tab though it has the focus)
foot -a "falken-browser.$fbbt" -T '[bank.com] Sign in' sh -c 'sleep 60' >/dev/null 2>&1 & FBBF=$!
fbbwait 20 "bank.com" fbbws; sleep 2
fbbr=$(timeout --foreground 60 osyr browser read --json | wj 'd["data"]["title"]' 2>/dev/null)
fbbs=$(fbbws)
echo "$fbbs" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if any(n == "[bank.com] Sign in" for a, n in d["2"]) else 1)' \
    && [ "$fbbr" = "Bar one" ] && ! fbbshown | grep -qF "Bar one" && pass bar-stranger-window-not-a-tab \
    || fail bar-stranger-window-not-a-tab "$fbbr $fbbs"
kill $FBBF 2>/dev/null; sleep 1
timeout --foreground 60 osyr browser open http://127.0.0.1:8805/opener --json >/dev/null 2>&1
# (the page with its button first: without KVM the open's own wait can end before it is there)
i=0; while [ $i -lt 60 ] && [ "$(timeout --foreground 60 osyr browser read --json 2>/dev/null | wj 'd["data"]["title"]' 2>/dev/null)" != "Bar opener" ]; do sleep 1; i=$((i+1)); done
swaymsg "[app_id=\"^falken-browser\\.$fbbt\$\"] focus" >/dev/null 2>&1; sleep 1; wtype -k space
# (the popup is named at once, its address once it has committed: without KVM some seconds later)
i=0; while [ $i -lt 80 ] && ! grep -qxF -- 'address http://127.0.0.1:8805/signin?client=x' "$fbbd/$fbbt" 2>/dev/null; do
    sleep 0.5; i=$((i+1)); done
grep -qxF -- 'address http://127.0.0.1:8805/signin?client=x' "$fbbd/$fbbt" && grep -qxF 'view popup' "$fbbd/$fbbt" \
    && pass bar-popup-named || fail bar-popup-named "$(cat "$fbbd/$fbbt" 2>&1)"
wtype -M ctrl -k w -m ctrl
fbbwait 20 "view page" cat "$fbbd/$fbbt" && pass bar-popup-closed-page-again || fail bar-popup-closed-page-again "$(cat "$fbbd/$fbbt" 2>&1)"
# Closing the tab on show (Ctrl+W in cog): the next one comes, the assistant reads it, cog's file goes
wtype -M ctrl -k w -m ctrl
fbbwait 30 "Bar two" fbbshown && [ "$(timeout --foreground 60 osyr browser read --json | wj 'd["data"]["title"]')" = "Bar two" ] \
    && [ ! -e "$fbbd/$fbbt" ] && pass bar-close-shows-next || fail bar-close-shows-next "$(fbbws) $(ls "$fbbd")"
# The bar dies: falken-tabbar starts it again, and the tab on show stays
fbbp=$(pgrep -f '^falken-tabbar --bar' | head -1)
[ -n "$fbbp" ] && kill -9 "$fbbp"
i=0; while [ $i -lt 20 ] && ! pgrep -f '^falken-tabbar --bar' | grep -vqx "$fbbp"; do sleep 0.5; i=$((i+1)); done
pgrep -f '^falken-tabbar --bar' | grep -vqx "$fbbp" && fbbshown | grep -qF "Bar two" && grep -q 'started again' "$fbberr" \
    && pass bar-restarted || fail bar-restarted "$(pgrep -af falken-tabbar) $(tail -3 "$fbberr" 2>&1)"
# The strip (BROWSER-PLAN 14.9): Super+Shift+P pins the tab on show with its committed address; the assistant's tabs
# do not change; falken-tabs refuses the assistant; a pinned tab that closes stays, not loaded (no engine), and a
# click loads it; a right click unpins; a damaged strip.json is set aside and the bar goes on
fbbstrip=${XDG_DATA_HOME:-$HOME/.local/share}/falken/browser/strip.json
fbbslots() { python3 -c 'import json,sys; print(json.dumps([(s["pin"], s["address"], "tab" in s) for s in json.load(open(sys.argv[1]))["slots"]]))' "$fbbstrip" 2>&1; }
wtype -M logo -M shift -k p -m shift -m logo
fbbwait 20 '[[true, "http://127.0.0.1:8805/two", true]' fbbslots && [ "$(stat -c %a "$fbbstrip")" = 600 ] \
    && [ "$(timeout --foreground 60 osyr browser tabs --json | wj 'len(d["data"]["tabs"])')" = 1 ] && falken-tabs list | grep -q pinned \
    && pass bar-pin-key || fail bar-pin-key "$(fbbslots) $(ls -la "$fbbstrip" 2>&1)"
OSYR_CHAT_SESSION=x falken-tabs list >/dev/null 2>&1; fbbrc=$?
[ "$fbbrc" = 3 ] && ! osyr browser --help 2>&1 | grep -q -e falken-tabs -e strip && pass bar-strip-person-only \
    || fail bar-strip-person-only "exit $fbbrc"
timeout --foreground 120 osyr browser open http://127.0.0.1:8805/three --new-tab --json >/dev/null 2>&1
fbbwait 20 "Bar three" fbbshown
timeout --foreground 60 osyr browser tabs --close 1 --json >/dev/null 2>&1
fbbwait 20 '[[true, "http://127.0.0.1:8805/two", false], [false, "http://127.0.0.1:8805/three", true]]' fbbslots \
    && [ "$(timeout --foreground 60 osyr browser tabs --json | wj 'len(d["data"]["tabs"])')" = 1 ] && [ "$(pgrep -cx cog)" = 1 ] \
    && pass bar-pinned-closed-not-loaded || fail bar-pinned-closed-not-loaded "$(fbbslots) $(pgrep -ax cog | cut -c1-80) $(ls "$fbbd") $(tail -5 "$fbberr" 2>&1)"
# (the pinned tab not loaded is its tile alone, at the left of the bar)
swaymsg "seat - cursor set $((fbbx - 6)) $(( $(fbby 2) - 10 ))" >/dev/null; swaymsg 'seat - cursor press button1' >/dev/null
swaymsg 'seat - cursor release button1' >/dev/null
fbbwait 40 "Bar two" fbbshown && fbbwait 20 '[[true, "http://127.0.0.1:8805/two", true]' fbbslots \
    && [ "$(timeout --foreground 60 osyr browser read --json | wj 'd["data"]["title"]')" = "Bar two" ] \
    && [ "$(timeout --foreground 60 osyr browser tabs --json | wj 'len(d["data"]["tabs"])')" = 2 ] \
    && pass bar-click-loads || fail bar-click-loads "$(fbbshown) $(fbbslots) $(tail -3 "$fbberr" 2>&1)"
swaymsg "seat - cursor set $fbbx $(( $(fbby 2) - 10 ))" >/dev/null; swaymsg 'seat - cursor press button3' >/dev/null
swaymsg 'seat - cursor release button3' >/dev/null
fbbwait 20 '[[false, "http://127.0.0.1:8805/two", true]' fbbslots && pass bar-right-click-unpins \
    || fail bar-right-click-unpins "$(fbbslots)"
# Site icons (BROWSER-PLAN 14.10): the real decode step (decode_apart: bubblewrap with no network and no home, the
# decoder's own limits) works in the image and gives exactly 4096 bytes; a picture that says it is 65535x65535 gives
# none. Only the wall wait is longer than a real computer's (this vm without KVM emulates every instruction: a decode
# cost 3.3 s of CPU here, 0.12 s on the server); the CPU limit is the image's own
fbbi=$(python3 -I -c 'import io,sys; sys.path.insert(0, "/usr/lib/falken/apps/browser"); import browser_icon as I
from PIL import Image
def run(data):
    try:
        return len(I.decode_apart(data, wait=120))
    except I.IconError as e:
        return str(e)
b = io.BytesIO(); Image.new("RGBA", (48, 48), (0, 128, 255, 200)).save(b, "PNG")
import struct, zlib
c = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d) & 0xFFFFFFFF)
bomb = b"\x89PNG\r\n\x1a\n" + c(b"IHDR", struct.pack(">IIBBBBB", 65535, 65535, 8, 6, 0, 0, 0)) + c(b"IDAT", zlib.compress(b"\0" * 64)) + c(b"IEND", b"")
good, bad = run(b.getvalue()), run(bomb)
print(good == 4096 and bad == "DECODE" or ("good", good, "bomb", bad, "cpu limit", I.CPU_SECONDS))' 2>&1)
[ "$fbbi" = True ] && pass bar-icon-decode-sandbox || fail bar-icon-decode-sandbox "$fbbi"
# A tab whose engine crashes (killed) stays, not loaded, with its last address; nothing starts it again
fbbc=$(python3 -c 'import json,os; print([t["pid"] for t in json.load(open(os.environ["XDG_RUNTIME_DIR"] + "/falken/browser/tabs.json"))["tabs"]][-1])')
kill -9 "$fbbc"
fbbwait 30 '[false, "http://127.0.0.1:8805/two", false]' fbbslots && sleep 3 && [ "$(pgrep -cx cog)" = 1 ] \
    && pass bar-crashed-tab-kept || fail bar-crashed-tab-kept "$(fbbslots) $(pgrep -ax cog)"
fbbp=$(pgrep -f '^falken-tabbar --bar' | head -1)
printf '{"strip": 1, "slots": [{"pin": true, "address": "javascript:alert(1)"}' > "$fbbstrip"
timeout --foreground 60 osyr browser open http://127.0.0.1:8805/four --json >/dev/null 2>&1
fbbwait 20 "Bar four" fbbshown; i=0; while [ $i -lt 20 ] && [ ! -e "$fbbstrip.damaged-1" ]; do sleep 0.5; i=$((i+1)); done
[ -e "$fbbstrip.damaged-1" ] && ! grep -q javascript "$fbbstrip" && [ "$(pgrep -f '^falken-tabbar --bar' | head -1)" = "$fbbp" ] \
    && ! grep -q -e 8805 -e 'Bar ' "$fbberr" && pass bar-strip-damaged-set-aside \
    || fail bar-strip-damaged-set-aside "$(ls "$(dirname "$fbbstrip")") $(tail -3 "$fbberr" 2>&1)"
fbbclose
# A new session (as after a logout or a reboot): the pinned tab and the tab that was open come back not loaded; the
# bar is on workspace 2 with nothing loaded (its first sync restores them), and a click loads the pinned one
timeout --foreground 120 osyr browser open http://127.0.0.1:8805/one --new-tab --json >/dev/null 2>&1
swaymsg 'workspace number 2' >/dev/null; fbbwait 20 "Bar one" fbbshown
wtype -M logo -M shift -k p -m shift -m logo
fbbwait 20 '[[true, "http://127.0.0.1:8805/one", true]' fbbslots
timeout --foreground 120 osyr browser open http://127.0.0.1:8805/three --new-tab --json >/dev/null 2>&1
fbbwait 20 '[false, "http://127.0.0.1:8805/three", true]' fbbslots
for p in $(pgrep -f '^falken-tabbar'); do kill -9 "$p"; done        # (the session ends: the bar, then the engines)
for p in $(pgrep -x cog); do kill -9 "$p"; done
sleep 1
rm -rf "$XDG_RUNTIME_DIR/falken/browser" "$XDG_RUNTIME_DIR/falken/browser-bar"   # (a new session: these are empty)
swaymsg 'workspace number 2' >/dev/null
# (started by sway, as at login: from this console it would keep the console's place when memory runs out, 0, and
# not the session's, -100, which [memorder] checks)
swaymsg exec /usr/lib/osyr/osyr-tabbar >/dev/null
fbbwait 30 '[[true, "http://127.0.0.1:8805/one", false], [false, "http://127.0.0.1:8805/three", false]]' fbbslots \
    && i=0 && while [ $i -lt 20 ] && [ "$(fbby 2)" -le "$fbby1" ]; do sleep 0.5; i=$((i+1)); done
[ "$(fbby 2)" -gt "$fbby1" ] && [ "$(pgrep -cx cog)" = 0 ] && [ -z "$(fbbws | wj 'd["2"]')" -o "$(fbbws | wj 'len(d["2"])')" = 0 ] \
    && pass bar-new-session-restores || fail bar-new-session-restores "$(fbbslots) $(fbby 2)/$fbby1 $(fbbws) $(tail -3 "$fbberr" 2>&1)"
swaymsg "seat - cursor set $((fbbx - 6)) $(( $(fbby 2) - 10 ))" >/dev/null; swaymsg 'seat - cursor press button1' >/dev/null
swaymsg 'seat - cursor release button1' >/dev/null
# (the bar acts only on tabs it has drawn, and it may not have painted its first buffer yet: the click is tried up
# to 5 times, the pointer moved away and back; 25 Dec 2026, the one click hit nothing on a computer with KVM)
fbbtry=1
while ! fbbwait 40 "Bar one" fbbshown && [ $fbbtry -lt 5 ]; do
    fbbtry=$((fbbtry + 1))
    swaymsg "seat - cursor set $((fbbx + 300)) $(( $(fbby 2) + 100 ))" >/dev/null; sleep 0.5
    swaymsg "seat - cursor set $((fbbx - 6)) $(( $(fbby 2) - 10 ))" >/dev/null; swaymsg 'seat - cursor press button1' >/dev/null
    swaymsg 'seat - cursor release button1' >/dev/null
done
fbbshown | grep -qF "Bar one" && fbbwait 20 '[[true, "http://127.0.0.1:8805/one", true]' fbbslots \
    && echo "PASS ${TAG}bar-new-session-click-loads: try $fbbtry of 5" \
    || fail bar-new-session-click-loads "try $fbbtry of 5 $(fbbshown) $(fbbslots) $(pgrep -ax cog | cut -c1-80) [$(pgrep -af 'falken-tabs|browser_link|falken-tabbar' | cut -c1-90 | tr '\n' ' ')] [$(ls "$XDG_RUNTIME_DIR/falken/browser" "$XDG_RUNTIME_DIR/falken/browser-bar" 2>&1 | tr '\n' ' ')] $(tail -5 "$fbberr" 2>&1) $(tail -3 "$HOME/.local/state/falken/browser-link.err" 2>/dev/null)"
# A new tab by hand: the bar's "+" (after the two tabs drawn, 220 each: the pinned one on show and the one not
# loaded), cog's Ctrl+T, Super+T. Each opens the address prompt EMPTY ("New tab" in its label, no address on its
# command line); what is typed opens in a new tab, the tab on show before stays; Esc opens nothing.
fbbtabs() { timeout --foreground 60 osyr browser tabs --json 2>/dev/null | wj 'len(d["data"]["tabs"])' 2>/dev/null || echo 0; }
fbbmenu_gone() { ! pgrep -x wmenu >/dev/null; }
# The new-tab prompt is there: its process, then a few seconds more (without KVM, wmenu loads its font and draws its
# surface seconds after it starts; a key sent before it has the keyboard goes to the window behind: 21 Dec 2026, an
# Esc went to cog and the prompt stayed, taking the next check's typing)
fbbprompt() { fbbwait 60 x sh -c 'pgrep -a wmenu | grep -F "New tab   Open or search:" | grep -v http && echo x' && sleep 4; }
# A prompt left over is ended, so that a later check never types into it (the FAIL line before names it)
fbbmenu_end() { for p in $(pgrep -x wmenu); do kill "$p" 2>/dev/null; done; fbbwait 20 x sh -c '! pgrep -x wmenu >/dev/null && echo x'; }
if fbbshown | grep -q ' on show$'; then   # (no tab, or not one: nothing to place "+" by, no window for Ctrl+T)
    echo "SKIP ${TAG}bar-plus-button-prompt-esc: no tab on show after the click (bar-new-session-click-loads)"
    echo "SKIP ${TAG}bar-ctrl-t-new-tab: no tab on show after the click (bar-new-session-click-loads)"
else
    fbbn=$(fbbtabs)
    swaymsg "seat - cursor set $((fbbx - 20 + 440 + 14)) $(( $(fbby 2) - 10 ))" >/dev/null; swaymsg 'seat - cursor press button1' >/dev/null
    swaymsg 'seat - cursor release button1' >/dev/null
    if fbbprompt; then
        wtype -k Escape; fbbwait 60 x sh -c '! pgrep -x wmenu >/dev/null && echo x'; sleep 2
        fbbmenu_gone && [ "$(fbbtabs)" = "$fbbn" ] && fbbshown | grep -qE '(^|\] )Bar one$' && pass bar-plus-button-prompt-esc \
            || fail bar-plus-button-prompt-esc "$(fbbtabs)/$fbbn $(fbbshown) [prompt still there: $(pgrep -a wmenu | tr '\n' ' ')] [focus: $(swaymsg -t get_seats 2>/dev/null | python3 -c 'import json,sys; print([s.get("focus") for s in json.load(sys.stdin)])' 2>&1)] $(tail -3 "$fbberr" 2>&1)"
    else fail bar-plus-button-prompt-esc "no prompt: $(pgrep -a wmenu) $(tail -3 "$fbberr" 2>&1)"; fi
    fbbmenu_gone || fbbmenu_end
    fbbapp=$(fbbws | wj 'd["2"][0][0]' 2>/dev/null); swaymsg "[app_id=\"^$fbbapp\$\"] focus" >/dev/null; sleep 1
    wtype -M ctrl -k t -m ctrl
    if fbbprompt; then
        wtype "http://127.0.0.1:8805/four"; wtype -M shift -k Return -m shift
        fbbwait 60 "Bar four" fbbshown && [ "$(fbbtabs)" = $((fbbn + 1)) ] \
            && timeout --foreground 60 osyr browser tabs --json | grep -q 'Bar one' && pass bar-ctrl-t-new-tab \
            || fail bar-ctrl-t-new-tab "$(fbbtabs)/$fbbn $(fbbshown) $(fbbws)"
    else fail bar-ctrl-t-new-tab "no prompt: $(pgrep -a wmenu) $(tail -3 "$HOME/.local/state/falken/browser-engine.err" 2>/dev/null | cut -c1-200)"; fi
    fbbwait 60 x sh -c '! pgrep -x wmenu >/dev/null && echo x'; fbbmenu_gone || fbbmenu_end
fi
fbbn=$(fbbtabs)
swaymsg 'workspace number 1' >/dev/null; sleep 1
wtype -M logo -k t -m logo
if fbbprompt; then
    wtype -k Escape; fbbwait 60 x sh -c '! pgrep -x wmenu >/dev/null && echo x'; sleep 2
    fbbmenu_gone && [ "$(fbbtabs)" = "$fbbn" ] && pass bar-super-t-prompt-esc \
        || fail bar-super-t-prompt-esc "$(fbbtabs)/$fbbn $(pgrep -a wmenu)"
else fail bar-super-t-prompt-esc "no prompt: $(pgrep -a wmenu)"; fi
fbbmenu_gone || fbbmenu_end
swaymsg 'workspace number 2' >/dev/null
# Sleeping tabs (BROWSER-PLAN 14.12). This VM's memory is not short: the person's own sleep (falken-tabs sleep --tab,
# the bar's long right press) and cog's "keep" line are what can be seen here; the bar's own decision is in
# tests/tabbar_headless.py with made-up figures.
falken-tabs sleep status | grep -qx 'Sleeping tabs: on.' && pass bar-sleep-default-on \
    || fail bar-sleep-default-on "$(falken-tabs sleep status 2>&1)"
falken-tabs sleep off >/dev/null && grep -qx 'sleep off' ~/.config/falken/browser-sleep.conf \
    && falken-tabs sleep on >/dev/null && grep -qx 'sleep on' ~/.config/falken/browser-sleep.conf \
    && pass bar-sleep-switch || fail bar-sleep-switch "$(cat ~/.config/falken/browser-sleep.conf 2>&1)"
fbbtab() { fbbws | python3 -c 'import json,sys; d=json.load(sys.stdin); print(next((a.split(".")[1] for w in ("2", "__i3_scratch") for a, n in d[w] if n.endswith(sys.argv[1])), ""))' "$1"; }
fbbkeep() { sed -n 's/^keep //p' "$XDG_RUNTIME_DIR/falken/browser-bar/$1" 2>/dev/null; }
# cog's keep line: a key typed into the page on show keeps the tab awake until its next committed load
timeout --foreground 120 osyr browser open http://127.0.0.1:8805/form --new-tab --json >/dev/null 2>&1
fbbwait 40 "Bar form" fbbshown; fbbf=$(fbbtab "Bar form"); sleep 2
fbbk0=$(fbbkeep "$fbbf"); swaymsg "[app_id=\"^falken-browser.$fbbf\$\"] focus" >/dev/null; sleep 1; wtype 'abc'
fbbwait 20 typed fbbkeep "$fbbf" && [ -z "$fbbk0" ] && pass bar-keep-typed || fail bar-keep-typed "before '$fbbk0' after '$(fbbkeep "$fbbf")' $(cat "$XDG_RUNTIME_DIR/falken/browser-bar/$fbbf" 2>&1 | head -4)"
timeout --foreground 60 osyr browser open http://127.0.0.1:8805/next --json >/dev/null 2>&1
fbbwait 40 "Bar next" fbbshown; sleep 1
[ -n "$fbbf" ] && ! fbbkeep "$fbbf" | grep -q typed && pass bar-keep-typed-ends-at-load \
    || fail bar-keep-typed-ends-at-load "'$(fbbkeep "$fbbf")'"
# the person puts a tab not on show to sleep: its engine ends, its slot stays ("asleep" in falken-tabs list), the
# assistant's list no longer has it; the tab on show is refused; the log line has no address or title. falken-tabs
# logs on its stderr: the bar's log (browser-bar.err) when the bar runs it (the long right press), the terminal when
# the person does, as here: its stderr is read (21 Dec 2026: the check looked in the bar's log, where it never goes)
wtype -M logo -k Left -m logo; sleep 2
fbbon=$(fbbtab "$(fbbshown)"); fbbn=$(fbbtabs); fbbpid=$(python3 -c 'import json,os,sys; print([t["pid"] for t in json.load(open(os.environ["XDG_RUNTIME_DIR"] + "/falken/browser/tabs.json"))["tabs"] if t["id"] == sys.argv[1]][0])' "$fbbf" 2>/dev/null)
fbbsl=/tmp/fbb-sleep.err
if [ -n "$fbbf" ] && [ "$fbbon" != "$fbbf" ] && falken-tabs sleep --tab "${fbbf#t}" >/dev/null 2>"$fbbsl"; then
    sleep 1
    [ "$(fbbtabs)" = $((fbbn - 1)) ] && ! timeout --foreground 60 osyr browser tabs --json | grep -q 'Bar next' \
        && ! kill -0 "$fbbpid" 2>/dev/null && falken-tabs list | grep -q asleep && [ -z "$(fbbtab "Bar next")" ] \
        && grep 'sleep: slot' "$fbbsl" | tail -1 | grep -q 'by hand' && ! grep -q -e 127.0.0.1 -e 'Bar ' "$fbbsl" \
        && pass bar-sleep-by-hand || fail bar-sleep-by-hand "$(fbbtabs)/$fbbn engine $(kill -0 "$fbbpid" 2>/dev/null && echo alive || echo ended) window '$(fbbtab "Bar next")' $(falken-tabs list 2>&1 | tail -3) [its log: $(tail -2 "$fbbsl")]"
else fail bar-sleep-by-hand "tab '$fbbf' on show '$fbbon': $(falken-tabs sleep --tab "${fbbf#t}" 2>&1)"; fi
falken-tabs sleep --tab "${fbbon#t}" >/dev/null 2>&1; fbbrc=$?
[ "$fbbrc" = 1 ] && [ -n "$(fbbtab "$(fbbshown)")" ] && pass bar-sleep-refuses-on-show || fail bar-sleep-refuses-on-show "rc $fbbrc"
# selected again, it loads at its committed address
fbbslot=$(falken-tabs list | grep -n asleep | head -1 | cut -d: -f1)
falken-tabs load "$fbbslot" >/dev/null 2>&1
fbbwait 60 "Bar next" fbbshown && ! falken-tabs list | grep -q asleep && pass bar-sleep-load-again \
    || fail bar-sleep-load-again "$(fbbshown) $(falken-tabs list 2>&1 | tail -3)"
fbbclose
rm -f "$fbbstrip" "$fbbstrip".damaged-* ~/.config/falken/browser-sleep.conf
# BROWSER-PLAN 15 (cog 0008 to 0010, with WebKit's sandbox on): paste in, a picture pasted as a file, a word selected
# by a double click and copied out, a file sent through osyr-file-pick (its real menu, typed into with wtype). The
# engine's log names no content and no file.
fbbeng=${XDG_STATE_HOME:-$HOME/.local/state}/falken/browser-engine.err
fbbat() { swaymsg -t get_tree | python3 -c 'import json,sys
def walk(n):
    if str(n.get("app_id") or "").startswith("falken-browser.") and n.get("visible"): return n["rect"]
    for c in n.get("nodes", []) + n.get("floating_nodes", []):
        r = walk(c)
        if r: return r
r = walk(json.load(sys.stdin)); print(r["x"] + int(sys.argv[1]), r["y"] + int(sys.argv[2]))' "$1" "$2"; }
fbbclick() { swaymsg "seat - cursor set $(fbbat "$1" "$2")" >/dev/null
    for k in $(seq 1 "${3:-1}"); do swaymsg 'seat - cursor press button1' >/dev/null; swaymsg 'seat - cursor release button1' >/dev/null; done; }
timeout --foreground 120 osyr browser open http://127.0.0.1:8805/basics --new-tab --json >/dev/null 2>&1
fbbwait 40 "Bar basics" fbbshown; sleep 2
# (the click is in the field: the page's first line, "Bar basics.", is 16 to 34 px down and a click there took the focus
# from the field, so the text pasted had nowhere to go, 21 Dec 2026; the field is about 50 to 92 px down)
printf 'pasted words' | wl-copy; sleep 1; fbbclick 40 70; wtype -s 300 -M ctrl -k v -m ctrl
fbbwait 20 "Bar pasted pasted words" fbbshown && pass basics-clipboard-in \
    || fail basics-clipboard-in "$(fbbshown) [$(grep -a 'Clipboard' "$fbbeng" 2>/dev/null | tail -3 | cut -c1-160 | tr '\n' ' ')]"
python3 -c 'import struct,sys,zlib
c=lambda k,d: struct.pack(">I",len(d))+k+d+struct.pack(">I",zlib.crc32(k+d)&0xffffffff)
sys.stdout.buffer.write(b"\x89PNG\r\n\x1a\n"+c(b"IHDR",struct.pack(">IIBBBBB",1,1,8,2,0,0,0))+c(b"IDAT",zlib.compress(b"\0\0\0\0"))+c(b"IEND",b""))' \
    | wl-copy --type image/png; sleep 1; wtype -s 300 -M ctrl -k v -m ctrl
fbbwait 20 "Bar image image/png" fbbshown && pass basics-image-paste || fail basics-image-paste "$(fbbshown)"
fbbclick 60 330 2; sleep 0.5; wtype -s 300 -M ctrl -k c -m ctrl; sleep 2
[ "$(wl-paste -n 2>/dev/null)" = Zebrafish ] && pass basics-select-copy || fail basics-select-copy "'$(wl-paste -n 2>&1 | head -c 80)'"
mkdir -p ~/Downloads; printf 'vm upload text\n' > ~/Downloads/vm-upload.txt
# (each of the picker's steps is a new menu: each is waited for, as fbbprompt does, before it is typed into. Without
# KVM a menu has the keyboard seconds after its process starts; 21 Dec 2026, fixed sleeps sent the typing to cog)
fbbpick() { fbbwait 60 x sh -c 'pgrep -a wmenu | grep -F -- "$1" >/dev/null && echo x' sh "$1" && sleep 4; }
fbbclick 60 120
fbbpick 'A file for the page (Esc cancels)   ~/' && { wtype -s 300 'Downloads/'; wtype -k Return; } \
    && fbbpick '~/Downloads/' && { wtype -s 300 'vm-upload'; wtype -k Return; } \
    && fbbpick 'Send to the page?' && wtype -s 300 -k Return
fbbwait 30 "Bar file vm-upload.txt vm upload text" fbbshown && pass basics-file-chooser \
    || fail basics-file-chooser "$(fbbshown) [menu: $(pgrep -a wmenu | grep -o -e 'A file for the page[^/]*/[^ ]*' -e 'Send to the page?' | tr '\n' ' ')]"
fbbmenu_gone || fbbmenu_end
grep -q 'Files: 1 chosen by the person, given to the page' "$fbbeng" && grep -q 'Clipboard: an image pasted into the page' "$fbbeng" \
    && ! grep -q -e 'pasted words' -e Zebrafish -e vm-upload "$fbbeng" && pass basics-logs-fixed-words \
    || fail basics-logs-fixed-words "$(grep -e Clipboard -e Files "$fbbeng" 2>&1 | tail -5)"
rm -f ~/Downloads/vm-upload.txt
fbbclose
kill $FBBS 2>/dev/null
unset OSYR_BROWSER_KEEP

# --- [idle] Idle lock (osyr-idle, osyr ui lock) -------------------------------------------------
idleargs() { tr '\0' ' ' < "/proc/$(pgrep -xn swayidle)/cmdline" 2>/dev/null; }
echo "$(idleargs)" | grep -q 'timeout 1200 osyr-idle lock' && pass idle-default-20min || fail idle-default-20min "$(idleargs)"
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1)
osyr ui lock 30 >/dev/null; sleep 2
grep -q '^LOCK_MINUTES=30$' ~/.config/osyr/idle.conf && echo "$(idleargs)" | grep -q 'timeout 1800 osyr-idle lock' \
    && [ "$(osyr ui lock --json | python3 -c 'import json,sys; print(json.loads(sys.stdin.read().strip().splitlines()[-1])["data"]["lock_minutes"])')" = 30 ] \
    && pass ui-lock-set || fail ui-lock-set "$(idleargs)"
# Lock off needs the administrator password, typed to sudo itself (here through a terminal: pwtty)
pwtty() { python3 - "$PW" "$@" <<'PYEOF'
import os, pty, sys, time
pw, argv = sys.argv[1], sys.argv[2:]
pid, fd = pty.fork()
if pid == 0:
    os.execvp(argv[0], argv)
out, sent, end = b"", False, time.time() + 60
while time.time() < end:
    try:
        b = os.read(fd, 1024)
    except OSError:
        break
    if not b:
        break
    out += b
    if not sent and b"assword" in out:
        os.write(fd, pw.encode() + b"\n"); sent = True
os.waitpid(pid, 0)
sys.stdout.write(out.decode(errors="replace"))
PYEOF
}
pwtty osyr ui lock off >/dev/null; sleep 2
# (no idle lock left: 'osyr-idle lock' as a word, not the start of logind's 'lock osyr-idle lock-fast', 10 Dec 2026)
! echo "$(idleargs)" | grep -qE 'osyr-idle lock( |$)' && echo "$(idleargs)" | grep -q 'lock osyr-idle lock-fast' && grep -q '^LOCK_MINUTES=0$' ~/.config/osyr/idle.conf \
    && pass ui-lock-off || fail ui-lock-off "$(idleargs)"
[ "$(osyr ui lock 999 --json | jcode)" = USAGE ] && pass ui-lock-bad || fail ui-lock-bad "?"
osyr ui lock 20 >/dev/null; sleep 2
pkill -STOP -x swayidle  # paused again during the checks (see above)
# A lock is ended by unlocking it (SIGUSR1): a swaylock that is killed is started again, plain, by osyr-idle
# (memory order, 20 Dec 2026), and the next check would find that one (ALREADY_LOCKED, no picture: 25 Dec)
unlock() { for p in $(pgrep -x swaylock); do kill -USR1 "$p" 2>/dev/null; done; sleep 2; }
# Installer pause: with /run/osyr/no-idle, osyr-idle does not lock
S mkdir -p /run/osyr; S touch /run/osyr/no-idle
# (an earlier swaylock, from the lock tests, does not count)
pre=$(pgrep -x swaylock >/dev/null && echo yes || echo no); unlock
osyr-idle lock; sleep 1
if pgrep -x swaylock >/dev/null; then fail idle-paused "swaylock started (one before: $pre)"; pkill -x swaylock; else pass idle-paused; fi
S rm -f /run/osyr/no-idle
# The lock before sleeping is the system's (10 Dec 2026: swayidle's before-sleep was refused an inhibitor and locked
# only after waking): part of sleep.target, and run by hand it locks this desktop and says so before returning
unlock
systemctl list-dependencies --plain sleep.target 2>/dev/null | grep -q osyr-sleep-lock.service \
    && ! echo "$(idleargs)" | grep -q before-sleep && pass sleep-lock-unit || fail sleep-lock-unit "$(systemctl list-dependencies --plain sleep.target 2>&1 | tr '\n' ' ')"
# the Bluetooth sleep hook and the recovery run harmlessly where there is no Bluetooth (22 Dec 2026)
out=$(S /usr/lib/systemd/system-sleep/osyr-bt-sleep pre 2>&1); rc=$?
[ "$rc" = 0 ] && pass bt-sleep-hook-pre || fail bt-sleep-hook-pre "rc=$rc $out"
out=$(S /usr/lib/osyr/osyr-bt-recover post 2>&1); rc=$?
[ "$rc" = 0 ] && pass bt-recover-post || fail bt-recover-post "rc=$rc $out"
out=$(S /usr/lib/osyr/osyr-bt-recover reset 2>&1)
case "$out" in *'"ok": true'*|*BT_NEVER_SEEN*) pass bt-recover-reset;; *) fail bt-recover-reset "$out";; esac
out=$(osyr bt reset --json 2>&1 | jcode); { [ "$out" = OK ] || [ "$out" = BT_PRESENT ] || [ "$out" = BT_NO_ADAPTER ]; } && pass bt-reset-cmd || fail bt-reset-cmd "$out"
out=$(S /usr/lib/osyr/osyr-sleep-lock 2>&1)
if echo "$out" | grep -q "screen locked uid=$(id -u) sway=[0-9]* by=sway" && pgrep -x swaylock >/dev/null; then pass sleep-lock-hook
else fail sleep-lock-hook "$out"; fi
# a second lock while locked does nothing (one Super+Ctrl+L gave 7 attempts on the laptop)
# (swaylock 1.8 runs its password check in a child of its own, also named swaylock: only the ones whose parent is
# not a swaylock are locks)
osyr-idle lock-now; n=0
for p in $(pgrep -x swaylock); do
    [ "$(cat "/proc/$(awk '{print $4}' "/proc/$p/stat" 2>/dev/null)/comm" 2>/dev/null)" = swaylock ] || n=$((n + 1))
done
[ "$n" = 1 ] && pass lock-once || fail lock-once "$n swaylock"
unlock

# --- [settings] The lock screen says what to do; the settings the assistant changes (9 Dec 2026) -------------
jval() { python3 -c 'import json,sys; d=json.loads(sys.stdin.read().strip().splitlines()[-1])["data"]; print(d'"$1"')'; }
unlock() { for p in $(pgrep -x swaylock); do kill -USR1 "$p" 2>/dev/null; done; sleep 2; }   # (as in [idle])
grep -qx indicator-idle-visible /etc/swaylock/config && pass lock-indicator-always || fail lock-indicator-always "$(cat /etc/swaylock/config | tail -3)"
# The picture: dark (the theme's background, #0c0f14 since the new look of 11 Dec 2026), the size of the screen, writing above the ring (the title) and below it (what to do, when),
# and those words in the person's language (there is no OCR in the image: the words are the ones drawn)
rm -f /tmp/lock.png; t0=$(date +%s%N); /usr/lib/osyr/osyr-lockimage /tmp/lock.png && li_ms=$(( ($(date +%s%N) - t0) / 1000000 )) && python3 -c "
from PIL import Image; im=Image.open('/tmp/lock.png').convert('RGB'); w,h=im.size
lit=lambda y0,y1: any(im.getpixel((x,y))[1]>150 for y in range(y0,y1) for x in range(0,w,2))
import sys; sys.exit(0 if w>=640 and h>=480 and max(im.getpixel((2,2)))<40 and lit(h//2-200,h//2-100) and lit(h//2+100,h//2+200) else 1)" \
    && PYTHONPATH=/usr/lib/osyr python3 -c "
from osyr import lockscreen, voice; t,l,s=lockscreen.lines(lang=voice.usual_language())
import sys; sys.exit(0 if t in ('Locked','Bloqueado') and ('Enter' in l or 'Intro' in l) and s[:3] in ('Loc','Blo') else 1)" \
    && pass lock-picture || fail lock-picture "$(ls -la /tmp/lock.png 2>&1)"
unlock
osyr-idle lock-now; sleep 2
args=$(tr '\0' ' ' < "/proc/$(pgrep -xn swaylock)/cmdline" 2>/dev/null)
# osyr-idle waits 4 s at most for the picture, then locks without it (the lock never waits): where drawing it took
# longer just above (QEMU without KVM: 4.3 s), the key's lock is the plain one and the trace says image=no
if echo "$args" | grep -q -- "-i /run/user/$(id -u)/osyr/lock.png -s center"; then pic=yes
elif [ "${li_ms:-0}" -ge 3000 ] && echo "$args" | grep -q -- "--ready-fd 3" && ! echo "$args" | grep -q -- " -i "; then
    pic=no; echo "INFO lock picture drawn in ${li_ms} ms here: the key's lock went without it, as it must"
else pic=bad; fi
[ $pic != bad ] \
    && pass lock-key-picture || fail lock-key-picture "$args"
[ -e "/run/user/$(id -u)/osyr/locked" ] && pass lock-marker || fail lock-marker "no marker while locked"
osyr a11y read --json > /tmp/a11y-lock.json 2>/dev/null
grep -q '"source": "lock"' /tmp/a11y-lock.json && pass a11y-on-lock || fail a11y-on-lock "$(cat /tmp/a11y-lock.json)"
pkill -x swaylock; sleep 1
# killed, not unlocked: the marker stays (the screen reader keeps taking the screen as locked)
[ -e "/run/user/$(id -u)/osyr/locked" ] && pass lock-marker-kept || fail lock-marker-kept "gone after a kill"
unlock   # (the one started after the kill)
rm -f "/run/user/$(id -u)/osyr/locked"
tail -n 20 ~/.local/state/osyr/tools.log | grep -q "\"idle lock\".*by=key image=$pic" && pass lock-traced || fail lock-traced "$(tail -n 3 ~/.local/state/osyr/tools.log)"
osyr ui screen-off 9 >/dev/null; osyr ui suspend 15 --battery >/dev/null; sleep 2
echo "$(idleargs)" | grep -q 'timeout 540 osyr-idle lock-off' && echo "$(idleargs)" | grep -q 'timeout 900 osyr-idle suspend battery' \
    && echo "$(idleargs)" | grep -q 'timeout 1800 osyr-idle suspend plugged' \
    && echo "$(idleargs)" | grep -q 'lock osyr-idle lock-fast' && pass idle-screen-off-suspend || fail idle-screen-off-suspend "$(idleargs)"
[ -s "/run/user/$(id -u)/osyr/lock-ready.png" ] && pass lock-ready-picture || fail lock-ready-picture "not drawn at swayidle start"
# Not asleep in the middle of something: a block inhibitor of sleep, as a recording or an update would hold
# (as root, as an update holds it: without polkit logind refuses a person's sleep inhibitor, "Access denied")
S true; sudo -n systemd-inhibit --what=idle:sleep --why=test sleep 20 & inh=$!; sleep 2
[ "$(osyr ui idle-busy 2>/dev/null | tail -n 1)" = INHIBITED ] && pass idle-busy-inhibited || fail idle-busy-inhibited "$(osyr ui idle-busy 2>&1)"
S pkill -f 'systemd-inhibit --what=idle:sleep --why=test' 2>/dev/null; kill $inh 2>/dev/null
osyr ui suspend off >/dev/null; sed -i '/^SCREEN_OFF_MINUTES=/d' ~/.config/osyr/idle.conf; osyr ui lock 20 >/dev/null; sleep 2
pkill -STOP -x swayidle
# (sudo remembered from S above: the command forgets it and asks; with no terminal it cannot be given)
S true; [ "$(osyr ui lock off --json </dev/null | jcode)" = SUDO_FAILED ] && grep -q '^LOCK_MINUTES=20$' ~/.config/osyr/idle.conf \
    && pass lock-off-password || fail lock-off-password "$(cat ~/.config/osyr/idle.conf)"
# The lid and the time zone: the root helper with no password, through the exact sudoers rule
sudo -k
osyr ui lid nothing --plugged >/dev/null 2>&1
grep -q '^HandleLidSwitchExternalPower=ignore$' /etc/systemd/logind.conf.d/50-osyr-lid.conf && \
    [ "$(osyr ui lid --json | jval '["plugged"]')" = nothing ] && pass lid-plugged-nothing || fail lid-plugged-nothing "$(cat /etc/systemd/logind.conf.d/50-osyr-lid.conf 2>&1)"
# applied at once: logind holds the new value (no restart)
busctl get-property org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager HandleLidSwitchExternalPower | grep -q '"ignore"' \
    && busctl get-property org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager HandleLidSwitch | grep -q '"suspend"' \
    && pass lid-applied-now || fail lid-applied-now "$(busctl get-property org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager HandleLidSwitchExternalPower 2>&1)"
[ "$(osyr ui lid nothing --json | jcode)" = LID_BATTERY_SUSPENDS ] && [ "$(osyr ui lid lock --json | jcode)" = LID_BATTERY_SUSPENDS ] \
    && pass lid-battery-refused || fail lid-battery-refused "?"
osyr ui lid suspend --plugged >/dev/null 2>&1
# Narrow: sudo itself refuses any other form (sudo -l -n: allowed or not, without running it), and the helper
# refuses what sudo lets through but is not a zone or the lid's word
sudo -k
# (run, not listed: an administrator's `sudo -l` lists any command, wheel allows everything with a password; -n makes
# sudo say a password is required instead of asking, and the helper never starts)
sudo -n /usr/lib/osyr/osyr-settings-root reboot 2>&1 | grep -q 'password is required'; r1=$?; [ $r1 = 0 ] && r1=1 || r1=0
sudo -n -l /usr/lib/osyr/osyr-settings-root timezone Europe/Madrid >/dev/null 2>&1; r2=$?
c3=$(sudo -n /usr/lib/osyr/osyr-settings-root timezone ../../etc/shadow 2>/dev/null | jcode)
c4=$(sudo -n /usr/lib/osyr/osyr-settings-root lid suspend ignore 2>/dev/null | jcode)
[ "$r1" != 0 ] && [ "$r2" = 0 ] && [ "$c3" = TIME_ZONE_UNKNOWN ] && [ "$c4" = USAGE ] && pass settings-helper-narrow \
    || fail settings-helper-narrow "sudo-reboot=$r1 sudo-zone=$r2 helper-shadow=$c3 helper-old-lid=$c4"
zone=$(osyr sys time --json | jval '["zone"]')
osyr sys time zone lisbon >/dev/null 2>&1
[ "$(readlink /etc/localtime)" = ../usr/share/zoneinfo/Europe/Lisbon ] && [ "$(osyr sys time zone --json | jval '["zone"]')" = Europe/Lisbon ] \
    && pass time-zone-set || fail time-zone-set "link $(readlink /etc/localtime); osyr says $(osyr sys time zone --json | jval '["zone"]')"
osyr sys time zone "$zone" >/dev/null 2>&1
[ "$(osyr sys time zones australia --json | jval '["zones"][0]["zone"]' | cut -d/ -f1)" != "" ] && pass time-zones || fail time-zones "?"
osyr sys time --json | grep -q '"automatic": ' && pass time-show || fail time-show "$(osyr sys time 2>&1)"
osyr ui keyboard us >/dev/null; sleep 1
swaymsg -t get_inputs -r | grep -q '"xkb_active_layout_name": "English (US)"' && pass keyboard-set || fail keyboard-set "$(swaymsg -t get_inputs -r | grep -m1 xkb_active)"
osyr ui keyboard es >/dev/null
osyr ui clock 12 >/dev/null; [ "$(osyr ui clock --json | jval '["hours"]')" = 12 ] && pass clock-12 || fail clock-12 "?"
osyr ui clock 24 >/dev/null

# --- M3 begin ---
# An ordinary person (in osyr-people, not in wheel) changes the time zone, is refused an administrator's setting, and
# a USB disk plugged in while they are on screen is mounted as them. Needs a second account 'vmperson' made by the
# test (useradd; removed at the end) and a pretend USB disk (the [disks] section's).
# (the checks run as the person, not root: useradd and sudo -u through S)
if id vmperson >/dev/null 2>&1 || S useradd -m -G osyr-people vmperson 2>/dev/null; then
    u=$(id -u vmperson)
    r=$(S -u vmperson sudo -n /usr/lib/osyr/osyr-settings-root timezone Europe/Madrid 2>&1 | tail -1)
    echo "$r" | grep -q '"ok": true' && pass m3-person-timezone || fail m3-person-timezone "$r"
    r=$(S -u vmperson sudo -n /usr/lib/osyr/osyr-settings-root llama-threads 2 2>&1 | tail -1)
    echo "$r" | grep -q ADMIN_ONLY || echo "$r" | grep -qi "password is required\|not allowed" && pass m3-person-refused-admin-setting || fail m3-person-refused-admin-setting "$r"
    [ -e /etc/osyr/llama-threads.conf ] && fail m3-no-threads-file "written" || pass m3-no-threads-file
    # logind's active session on seat0 is the person's (a login on tty2 started by the test); the disk is theirs
    if [ -n "$M3_DISK_PART" ] && [ "$(loginctl show-seat seat0 -p ActiveSession --value)" != "" ]; then
        sleep 5
        t=$(findmnt -rno TARGET,OPTIONS "$M3_DISK_PART" | head -1)
        case "$t" in /run/media/"$(loginctl show-session "$(loginctl show-seat seat0 -p ActiveSession --value)" -p Name --value)"/*) pass m3-disk-mounted-as-person;; *) fail m3-disk-mounted-as-person "$t";; esac
    fi
    S userdel -r vmperson >/dev/null 2>&1
else
    fail m3-person "could not create vmperson"
fi
# --- M3 end ---

# --- [hwtest] Guided hardware test (osyr-hwtest): no questions, what needs neither the graphical
# session nor the model; the result is collected by osyr-diag --quick
HW=$HOME/.local/state/osyr/hwtest
rm -rf "$HW"
osyr-hwtest --auto --no-send --only boot,boot-time,services,storage,memory,network > /tmp/hwtest.out 2>&1
python3 -c "import json,sys; r={x['test']:x['state'] for x in json.load(open('$HW/last.json'))['results']}; sys.exit(0 if r.get('boot')=='ok' and r.get('zram')=='ok' and 'internet' in r else 1)" \
    && pass hwtest-auto || fail hwtest-auto "$(tail -5 /tmp/hwtest.out | tr '\n' ' ')"
osyr-diag --local --quick > /tmp/diag3.out 2>&1
t3=$(sed -n 's/.*saved \(\/tmp\/[^ ]*\.tar\.gz\).*/\1/p' /tmp/diag3.out)
l3=$(gzip -dc "$t3" | tar -tf -)
echo "$l3" | grep -q 'hwtest.json$' && ! echo "$l3" | grep -q 'selftest.txt$' && pass diag-quick-hwtest || \
    fail diag-quick-hwtest "$(echo "$l3" | grep -c .) files; $(tail -2 /tmp/diag3.out | tr '\n' ' ')"
# The problem description (asked when there is a terminal; here with --message)
osyr-diag --local --quick --no-screenshots --message "the wifi drops" > /tmp/diag4.out 2>&1
t4=$(sed -n 's/.*saved \(\/tmp\/[^ ]*\.tar\.gz\).*/\1/p' /tmp/diag4.out)
gzip -dc "$t4" | tar -xOf - "$(basename "$t4" .tar.gz)/description.txt" 2>/dev/null | grep -q '^the wifi drops$' && \
    pass diag-description || fail diag-description "$(tail -2 /tmp/diag4.out | tr '\n' ' ')"

# --- [swap] Memory: compressed swap in RAM -------------------------------------------------------
grep -q '^/dev/zram0' /proc/swaps && [ "$(cat /proc/sys/vm/swappiness)" = 150 ] && pass zram-swap || \
    fail zram-swap "$(cat /proc/swaps | tail -1) swappiness=$(cat /proc/sys/vm/swappiness)"

# --- [memorder] When memory runs out: who is ended first (osyr/memorder.py, docs/ARCHITECTURE.md; 20 Dec 2026) ----
# The table's values on the live processes, the pressure killer running, then a memory hog in a tab's own scope
# (osyr-web.slice, OOMPolicy=kill, at 900 as a tab not on show): it is ended (by systemd-oomd or the kernel) and the
# session's bus, the sound and sway are the same processes afterwards; oom.txt names it.
# (the serial console's login has no SWAYSOCK; and it is at 0 and cannot go lower: what is started from it here is
# never below 0. The session's programs are started through sway, as the login on tty1 starts them)
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
moadj() { for p in $(pgrep -x -u "$(id -u)" "$1" 2>/dev/null); do cat "/proc/$p/oom_score_adj"; done | sort -u | tr '\n' ' '; }
# (who started a process, for a failure's detail: "pid:name:adj" up the parents, to the first one not the person's)
moup() { p=$1; i=0; while [ -n "$p" ] && [ "$p" -gt 1 ] && [ $i -lt 8 ]; do
    printf '%s:%s:%s ' "$p" "$(cat /proc/$p/comm 2>/dev/null)" "$(cat /proc/$p/oom_score_adj 2>/dev/null)"
    p=$(sed -n 's/^PPid:[[:space:]]*//p' "/proc/$p/status" 2>/dev/null); i=$((i+1)); done; }
for want in "sway -100" "pipewire -100" "wireplumber -100" "mako -100" "falken-tabbar -100"; do
    n=${want% *}; v=${want#* }; got=$(moadj "$n")
    [ "$got" = "$v " ] && pass "memorder-$n" || fail "memorder-$n" "want $v, got '$got' [$(moup "$(pgrep -x -u "$(id -u)" "$n" | head -1)")]"
done
# the session's message bus (dbus.service): -100. The accessibility bus (at-spi-dbus-bus.service, a dbus-daemon too)
# is an ordinary user service, at 100: nothing in the image reads it (docs/ACCESSIBILITY-PLAN.md)
mobus=$(systemctl --user show -p MainPID --value dbus.service 2>/dev/null)
[ -n "$mobus" ] && [ "$mobus" != 0 ] && [ "$(cat "/proc/$mobus/oom_score_adj" 2>/dev/null)" = -100 ] && pass memorder-dbus-daemon || \
    fail memorder-dbus-daemon "session bus pid '$mobus' at '$(cat "/proc/$mobus/oom_score_adj" 2>/dev/null)'; all: $(for p in $(pgrep -x -u "$(id -u)" dbus-daemon); do
        printf '%s:%s:%s ' "$p" "$(cat /proc/$p/oom_score_adj)" "$(tr '\0' ' ' </proc/$p/cmdline | cut -c1-80)"; done)"
for p in $(pgrep -x -u "$(id -u)" dbus-daemon); do [ "$p" = "$mobus" ] && continue
    echo "INFO memorder: another dbus-daemon $p at $(cat /proc/$p/oom_score_adj 2>/dev/null): $(tr '\0' ' ' </proc/$p/cmdline 2>/dev/null | cut -c1-100)"; done
um=$(pgrep -x -u "$(id -u)" systemd | head -1)
[ -n "$um" ] && [ "$(cat /proc/$um/oom_score_adj)" = -100 ] && pass memorder-user-manager || \
    fail memorder-user-manager "$(cat /proc/$um/oom_score_adj 2>/dev/null)"
[ "$(systemctl --user show -p DefaultOOMScoreAdjust --value 2>/dev/null)" = 100 ] && pass memorder-user-default || \
    fail memorder-user-default "$(systemctl --user show -p DefaultOOMScoreAdjust --value 2>&1)"
[ "$(systemctl show -p OOMScoreAdjust --value osyr-llama 2>/dev/null)" = 500 ] && pass memorder-llama || \
    fail memorder-llama "$(systemctl show -p OOMScoreAdjust --value osyr-llama 2>&1)"
systemctl is-active -q systemd-oomd && pass memorder-oomd-runs || fail memorder-oomd-runs "$(systemctl is-active systemd-oomd 2>&1)"
# the locker: started by the lock key's own path (sway runs `osyr-idle lock-now`), then unlocked by ending it (as
# [idle] does)
# (without KVM the lock's picture alone may take its 4 s, and swaylock its own seconds to start: the lock is waited
# for, 60 s at most, then its place is read; 21 Dec 2026, a fixed 4 s found no swaylock yet)
swaymsg exec 'osyr-idle lock-now' >/dev/null 2>&1
i=0; while [ $i -lt 60 ] && ! pgrep -x -u "$(id -u)" swaylock >/dev/null; do sleep 1; i=$((i+1)); done; sleep 1
[ "$(moadj swaylock)" = "-200 " ] && pass memorder-swaylock || \
    fail memorder-swaylock "'$(moadj swaylock)' after ${i}s [$(moup "$(pgrep -x -u "$(id -u)" swaylock | head -1)")] sway=${SWAYSOCK:-none} [$(grep -a '"idle lock"' ~/.local/state/osyr/tools.log 2>/dev/null | tail -2 | cut -c1-200 | tr '\n' ' ')]"
for p in $(pgrep -x -u "$(id -u)" swaylock); do kill -USR1 "$p"; done; sleep 2
# two tabs opened by the browser (http only: it refuses data: and file: addresses), each engine in its own scope: the
# one on show at 800 with its WebKit processes, the other at 900; the bar shows the other one and the two change
# places. oomctl lists only units that are active: with the tabs open, osyr-web.slice is there
moclose() { for k in $(seq 1 "$(timeout 60 osyr browser tabs --json | wj 'len(d["data"]["tabs"])' 2>/dev/null || echo 0)"); do
    timeout 60 osyr browser tabs --close 1 --json >/dev/null 2>&1; done; }
rm -rf /tmp/mo && mkdir /tmp/mo && printf '<title>mo1</title>mo1' > /tmp/mo/1.html && printf '<title>mo2</title>mo2' > /tmp/mo/2.html
python3 -m http.server 8809 --bind 127.0.0.1 -d /tmp/mo >/dev/null 2>&1 & MOSRV=$!
sleep 1
moclose
moo1=$(timeout 120 osyr browser open http://127.0.0.1:8809/1.html --json 2>/dev/null | jcode 2>/dev/null)
moo2=$(timeout 120 osyr browser open http://127.0.0.1:8809/2.html --new-tab --json 2>/dev/null | jcode 2>/dev/null)
sleep 4
oomctl 2>/dev/null | grep -q 'osyr-web.slice' && pass memorder-oomd-watches-tabs || \
    fail memorder-oomd-watches-tabs "$(oomctl 2>&1 | head -5 | tr '\n' ' ')"
# the engines (cog), oldest tab first: "tN pid" by the tab's number
mocogs() { for p in $(pgrep -x -u "$(id -u)" cog); do t=$(tr '\0' '\n' <"/proc/$p/cmdline" | sed -n 's/^--gapplication-app-id=falken-browser\.t//p')
    [ -n "$t" ] && echo "$t $p"; done | sort -n | awk '{print $2}' | tr '\n' ' '; }
# the oom_score_adj of a tab's WebKit web processes, read from its scope's members
mowpe() { cg=$(cut -d: -f3 "/proc/$1/cgroup" 2>/dev/null)
    for p in $(cat "/sys/fs/cgroup$cg/cgroup.procs" 2>/dev/null); do
        [ "$(cat /proc/$p/comm 2>/dev/null)" = WPEWebProcess ] && cat "/proc/$p/oom_score_adj"; done | sort -u | tr '\n' ' '; }
# (for a failure's detail: every member of an engine's cgroup, "name:adj:owner")
momem() { cg=$(cut -d: -f3 "/proc/$1/cgroup" 2>/dev/null); printf '%s=' "${cg##*/}"
    for p in $(cat "/sys/fs/cgroup$cg/cgroup.procs" 2>/dev/null | head -12); do
        printf '%s:%s:%s ' "$(cat /proc/$p/comm 2>/dev/null)" "$(cat /proc/$p/oom_score_adj 2>/dev/null)" "$(stat -c %u /proc/$p 2>/dev/null)"; done; }
moerr() { tail -n 4 "${XDG_STATE_HOME:-$HOME/.local/state}/falken/browser-engine.err" 2>/dev/null | sed -E 's/\?[^ >]*//g' | tr '\n' ' ' | cut -c1-300; }
motabs=$(mocogs); mo1=$(echo "$motabs" | cut -d" " -f1); mo2=$(echo "$motabs" | cut -d" " -f2)
cg=$(cut -d: -f3 "/proc/$mo2/cgroup" 2>/dev/null)
case "$cg" in */osyr-web.slice/osyr-web-t*.scope) pass memorder-tab-scope ;;
    *) fail memorder-tab-scope "cgroup '$cg' (opens ${moo1:-none} ${moo2:-none}; engines '$motabs'; cog: $(pgrep -ax cog | cut -c1-60 | tr '\n' ' ')) engine=[$(moerr)]" ;; esac
[ "$(mowpe "$mo2")" = "800 " ] && [ "$(mowpe "$mo1")" = "900 " ] && pass memorder-webprocess-shown-hidden || \
    fail memorder-webprocess-shown-hidden "shown '$(mowpe "$mo2")' hidden '$(mowpe "$mo1")' (tabs $motabs) [$(momem "$mo2")] [$(momem "$mo1")]"
# (the bar moves them after the switch: without KVM that took more than 3 s on 21 Dec 2026, the failure's own detail,
# read a moment later, already showing them swapped; waited for, 30 s at most, then read once more)
falken-tabbar --send left >/dev/null 2>&1
i=0; while [ $i -lt 30 ] && ! { [ "$(mowpe "$mo1")" = "800 " ] && [ "$(mowpe "$mo2")" = "900 " ]; }; do sleep 1; i=$((i+1)); done
[ "$(mowpe "$mo1")" = "800 " ] && [ "$(mowpe "$mo2")" = "900 " ] && pass memorder-webprocess-switch || \
    fail memorder-webprocess-switch "after ${i}s: shown '$(mowpe "$mo1")' hidden '$(mowpe "$mo2")' [$(momem "$mo1")] [$(momem "$mo2")]"
moclose
kill "$MOSRV" 2>/dev/null; rm -rf /tmp/mo
# the hog: grows until something is ended; it must be the hog, never the bus or the sound
before="$(pgrep -x -u "$(id -u)" dbus-daemon) $(pgrep -x -u "$(id -u)" pipewire) $(pgrep -x -u "$(id -u)" sway)"
timeout 600 systemd-run --user --scope --quiet --slice=osyr-web.slice --unit=osyr-web-t999-0a0b0c \
    --property=OOMPolicy=kill -- sh -c 'echo 900 > /proc/self/oom_score_adj; exec python3 -c "
b = []
while True: b.append(bytearray(64 << 20))"' >/dev/null 2>&1; hrc=$?
after="$(pgrep -x -u "$(id -u)" dbus-daemon) $(pgrep -x -u "$(id -u)" pipewire) $(pgrep -x -u "$(id -u)" sway)"
[ "$hrc" -ne 124 ] && [ "$before" = "$after" ] && pass memorder-hog-ended-first || \
    fail memorder-hog-ended-first "rc=$hrc before=[$before] after=[$after]"
python3 -I -c 'import sys; sys.path.insert(0, "/usr/lib/osyr"); from osyr import memorder; print(memorder.diag_text())' \
    > /tmp/memorder-oom.txt 2>&1
grep -q 'ended a browser tab (t999)\|kernel ended python3' /tmp/memorder-oom.txt && pass memorder-oom-txt || \
    fail memorder-oom-txt "$(head -6 /tmp/memorder-oom.txt | tr '\n' ' ')"
rm -f /tmp/memorder-oom.txt

# --- [power] Temperature and power -------------------------------------------------------------
c=$(osyr sys thermal --json | jcode); { [ "$c" = OK ] || [ "$c" = THERMAL_NO_SENSOR ]; } && pass sys-thermal || fail sys-thermal "$c"
# (the VM has no battery: the field is there and empty)
osyr sys power --json | grep -q '"battery": null' && pass power-no-battery || fail power-no-battery "$(osyr sys power --json)"
osyr sys power --json | grep -q '"on_ac": true' && pass power-on-ac || fail power-on-ac "$(osyr sys power 2>&1)"
[ "$(systemctl show -p Result --value osyr-power.service)" = success ] && pass power-service || \
    fail power-service "$(systemctl status osyr-power.service --no-pager 2>&1 | tail -3 | tr '\n' ' ')"
[ -z "$(S osyr sys power apply --profile battery --json | grep -v '"ok": true')" ] && pass power-battery-apply || fail power-battery-apply "?"
S osyr sys power apply --profile ac >/dev/null

# --- [voices] One voice at a time: the second cuts off the whole first one; speaking (recording) silences it ---
python3 - > /tmp/voices.out 2>&1 <<'PYEOF'
import sys, time, subprocess
sys.path.insert(0, "/usr/lib/osyr")
from osyr import voice
def n():  # live voice processes (espeak or Piper, and their player)
    out = subprocess.run(["pgrep", "-c", "^(espeak|pw-play|sherpa-onnx-off)$"], capture_output=True, text=True).stdout
    return int(out or 0)
voice.speak("Primera frase de prueba. " * 30, "es"); time.sleep(8)
voice.speak("Segunda frase de prueba. " * 30, "es"); time.sleep(8)
a, g = n(), len(voice._voices())
voice.stop_speaking(); time.sleep(2)
print(g, a > 0, n(), voice.speaking())
PYEOF
[ "$(tail -1 /tmp/voices.out)" = "1 True 0 False" ] && pass voice-one-at-a-time || fail voice-one-at-a-time "$(tail -3 /tmp/voices.out | tr '\n' ' ')"

# --- [talk] Hands-free conversation (osyr/talk.py): the speech recogniser (asr-server) kept loaded on a Unix socket, echo cancellation, the mode on and off (7 Dec) ---
grep -q 'Mod1+space exec osyr-voice talk' /etc/sway/config && pass talk-key || fail talk-key "Super+Alt+Space not bound"
[ -x /opt/asr/bin/asr-server ] && pass talk-asr-server-installed || fail talk-asr-server-installed "no asr-server"
[ -f /usr/lib/spa-0.2/aec/libspa-aec-webrtc.so ] && pass talk-aec-webrtc || fail talk-aec-webrtc "PipeWire built without webrtc-audio-processing"
osyr-voice talk >/dev/null 2>&1; [ $? -eq 1 ] && pass talk-without-chat || fail talk-without-chat "osyr-voice talk with no chat open"
# A Piper sentence, taken to 16 kHz, understood by the server kept loaded; the socket is the user's
# alone, there is no TCP port and no /load
timeout 300 /opt/sherpa-onnx/bin/sherpa-onnx-offline-tts --vits-model=/usr/share/osyr/models/piper/es/model.onnx \
    --vits-tokens=/usr/share/osyr/models/piper/es/tokens.txt --vits-data-dir=/usr/share/osyr/models/piper/espeak-ng-data \
    --num-threads=2 --output-filename=/tmp/talk-es.wav "Hola, buenos días. ¿Qué tiempo hace hoy en Madrid?" >/dev/null 2>&1
timeout 900 python3 - > /tmp/talk-stt.out 2>&1 <<'PYEOF'
import array, os, stat, subprocess, sys, time, wave
sys.path.insert(0, "/usr/lib/osyr")
from osyr import talk
w = wave.open("/tmp/talk-es.wav")
a = array.array("h", w.readframes(w.getnframes()))
step = w.getframerate() / 16000
pcm = array.array("h", (a[int(i * step)] for i in range(int(len(a) / step)))).tobytes()
s = talk.Stt()
t = time.time(); ok = s.start(); print("load", round(time.time() - t, 1), ok)
print("mode", oct(stat.S_IMODE(os.stat(s.sock).st_mode)))
tcp = subprocess.run(["ss", "-ltnpH"], capture_output=True, text=True).stdout
print("tcp", "asr-server" in tcp)
t = time.time(); text, lang = s.transcribe(pcm, "es"); print("es", round(time.time() - t, 1), text)
t = time.time(); text, lang = s.transcribe(pcm, "auto"); print("auto", round(time.time() - t, 1), lang, text)
c = talk.UnixHTTP(s.sock); c.request("POST", "/load", b"x", {"Content-Type": "text/plain"}); r = c.getresponse(); r.read()
print("load-endpoint", r.status)
s.stop()
print("after", os.path.exists(s.sock), subprocess.run(["pgrep", "-x", "asr-server"], capture_output=True).returncode)
PYEOF
grep -q "^load .* True" /tmp/talk-stt.out && pass talk-stt-starts || fail talk-stt-starts "$(tail -3 /tmp/talk-stt.out | tr '\n' ' ')"
grep -q "^mode 0o600" /tmp/talk-stt.out && grep -q "^tcp False" /tmp/talk-stt.out && pass talk-stt-socket-private || \
    fail talk-stt-socket-private "$(grep -E '^(mode|tcp)' /tmp/talk-stt.out | tr '\n' ' ')"
grep -qi "^es .*buenos d" /tmp/talk-stt.out && pass talk-stt-understands || fail talk-stt-understands "$(grep '^es' /tmp/talk-stt.out)"
grep -q "^auto .* es " /tmp/talk-stt.out && pass talk-stt-detects || fail talk-stt-detects "$(grep '^auto' /tmp/talk-stt.out)"
grep -q "^load-endpoint 404" /tmp/talk-stt.out && pass talk-stt-no-load || fail talk-stt-no-load "$(grep '^load-endpoint' /tmp/talk-stt.out)"
grep -q "^after False 1" /tmp/talk-stt.out && pass talk-stt-stops || fail talk-stt-stops "$(grep '^after' /tmp/talk-stt.out)"
echo "talk timings: $(grep -E '^(load|es|auto) ' /tmp/talk-stt.out | cut -c1-14 | tr '\n' ' ')"
# Whether this computer is fast enough for a conversation: measured once (espeak's sentence), kept, then read
timeout 300 python3 - > /tmp/talk-speed.out 2>&1 <<'PYEOF'
import json, os, sys, time
sys.path.insert(0, "/usr/lib/osyr")
os.environ["XDG_STATE_HOME"] = "/tmp/talk-speed-state"
from osyr import talk
d = talk.speed_check("es")
server = d.pop("server", None)   # (the measured model's server, still running: talk mode takes it; here it is stopped)
if server:
    server.stop()
print("first", d.get("ok") in (True, False), d.get("measured"), json.dumps(d))
t0 = time.time(); d2 = talk.speed_check("es")
print("second", d2.get("measured"), d2.get("ok") == d.get("ok"), round(time.time() - t0, 2))
PYEOF
grep -q "^first True True" /tmp/talk-speed.out && grep -q "^second False True" /tmp/talk-speed.out && pass talk-speed-decided || \
    fail talk-speed-decided "$(tail -3 /tmp/talk-speed.out | tr '\n' ' ')"
echo "INFO talk speed: $(grep '^first' /tmp/talk-speed.out | cut -c1-300)"
# The mode itself with the VM's microphone: on (echo canceller, recorder, server), the bar's file, off cleans up;
# the voice to the canceller's sink, cut at once
timeout 300 python3 - > /tmp/talk-mode.out 2>&1 <<'PYEOF'
import os, subprocess, sys, time
sys.path.insert(0, "/usr/lib/osyr")
from osyr import talk
def running(name):
    return subprocess.run(["pgrep", "-f", name], capture_output=True).returncode == 0
# (the speed decision apart, below: a slow VM must not keep the mode itself from being checked)
t = talk.Talk(lambda text, lang: print("heard", text), show=print, speed=lambda lang, show: {"ok": None})
ok, how = t.start()
print("on", ok, how)
time.sleep(2)
print("aec-nodes", talk.AEC_SOURCE in subprocess.run(["pw-cli", "ls", "Node"], capture_output=True, text=True).stdout)
print("recording", running("pw-record .*--raw"), "state", os.path.exists(talk.state_file()))
t.speaker.say("Esta es una frase bastante larga para comprobar que la voz se corta en el acto.", "es")
t.speaker.say("Y esta no se debería oír.", "es")
# (waits for the voice to start, up to 30 s: a fixed 4 s found nothing playing on 8 Dec, and that
# check cannot tell a slow synthesis from no sound at all; how long it took is printed)
w0 = time.time()
while not running("pw-play") and time.time() - w0 < 30:
    time.sleep(0.2)
time.sleep(1)
playing = running("pw-play")
t0 = time.time(); t.barge_in(); time.sleep(0.3)
print("cut", playing, running("pw-play"), round(time.time() - t0, 1), "started after", round(time.time() - w0 - 1.3, 1),
      "s", [s for s in t.speaker.spoken])
t.stop()
time.sleep(1)
print("off", t.on, running("pw-record .*--raw"), running("asr-server"), running("talk-echo-cancel"),
      os.path.exists(talk.state_file()))
PYEOF
grep -q "^on True with echo cancellation" /tmp/talk-mode.out && pass talk-on-with-aec || fail talk-on-with-aec "$(grep -m2 -E '^on|Error' /tmp/talk-mode.out)"
grep -q "^aec-nodes True" /tmp/talk-mode.out && pass talk-aec-nodes || fail talk-aec-nodes "$(grep '^aec' /tmp/talk-mode.out)"
grep -q "^recording True state True" /tmp/talk-mode.out && pass talk-recording || fail talk-recording "$(grep '^recording' /tmp/talk-mode.out)"
grep -q "^cut True False" /tmp/talk-mode.out && pass talk-barge-in-cuts || fail talk-barge-in-cuts "$(grep '^cut' /tmp/talk-mode.out)"
grep -q "^off False False False False False" /tmp/talk-mode.out && pass talk-off-closes-all || fail talk-off-closes-all "$(tail -2 /tmp/talk-mode.out | tr '\n' ' ')"

# --- [anywhere] Voice anywhere (docs/VOICE-ANYWHERE.md 11.2): Super+A's floating prompt, its socket, the hidden voice files, the window in front, the guard ---
# No model turn: the chat runs in a pseudo-terminal of this script's and gets only slash commands (/help) from the
# prompt. QEMU has no KVM: every wait is bounded. Lines checked against the guard are only classified (data), never run.
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
AWR=$XDG_RUNTIME_DIR; AWD=/tmp/anywhere; rm -rf "$AWD"; mkdir -p "$AWD"
AWLOG=${XDG_STATE_HOME:-$HOME/.local/state}/osyr/chat.log; AWTOOLS=${XDG_STATE_HOME:-$HOME/.local/state}/osyr/tools.log
aw_wait() { n=$1; shift; i=0; while [ "$i" -lt "$n" ]; do "$@" && return 0; sleep 1; i=$((i+1)); done; return 1; }
aw_py() { awc=$1; shift; python3 -I -c "import sys; sys.path.insert(0, '/usr/lib/osyr'); $awc" "$@"; }
# the prompt's windows in sway's tree: "F:<pid>" floating, "T:<pid>" tiled
aw_win() { swaymsg -t get_tree -r 2>/dev/null | python3 -I -c '
import json, sys
def walk(n, fl=False):
    yield n, fl
    for c in n.get("nodes", []):
        yield from walk(c, False)
    for c in n.get("floating_nodes", []):
        yield from walk(c, True)
try:
    t = json.load(sys.stdin)
except ValueError:
    t = {}
print(" ".join(("F" if fl else "T") + ":" + str(n.get("pid")) for n, fl in walk(t) if n.get("app_id") == "osyr-ask"))'; }
aw_up() { [ -n "$(aw_win)" ]; }
aw_down() { [ -z "$(aw_win)" ]; }
aw_mark() { [ "$(aw_py 'from osyr import ask; print(bool(ask.live_window()))')" = True ]; }
aw_nomark() { [ "$(aw_py 'from osyr import ask; print(bool(ask.live_window()))')" = False ]; }
aw_lines() { wc -l < "$AWLOG" 2>/dev/null || echo 0; }
aw_since() { tail -n +"$(($1 + 1))" "$AWLOG" 2>/dev/null; }
aw_toolcode() { grep -a "\"$1\"" "$AWTOOLS" 2>/dev/null | tail -1 | python3 -I -c 'import json,sys; l=sys.stdin.read().strip(); print(json.loads(l).get("code") if l else "")'; }
grep -q '^bindsym $mod+a exec osyr-voice ask$' /etc/sway/config && pass anywhere-superA-bound || fail anywhere-superA-bound "$(grep -n 'osyr-voice ask' /etc/sway/config)"
grep -q 'for_window \[app_id="^osyr-ask$"\] floating enable' /etc/sway/config && pass anywhere-prompt-rule || fail anywhere-prompt-rule "no floating rule for osyr-ask"
if pgrep -x -u "$(id -u)" osyr-chat >/dev/null; then
    echo "INFO anywhere: a chat was already running (from an earlier section): ended first"
    for p in $(pgrep -x -u "$(id -u)" osyr-chat); do kill "$p" 2>/dev/null; done; sleep 2
fi
# Without a chat: Super+A's command gives a notice and its trace code, and no window
osyr-voice ask >/dev/null 2>&1; rc=$?
[ "$rc" = 1 ] && [ "$(aw_toolcode 'voice ask')" = NO_CHAT ] && aw_down && pass anywhere-no-chat-notice || \
    fail anywhere-no-chat-notice "rc=$rc code=$(aw_toolcode 'voice ask') win=$(aw_win)"
# Push to talk without a chat: its files only in the hidden runtime folder, none at the old places
rm -f "$AWR/osyr-voice.wav" "$AWR/osyr-voice.pid"
osyr-voice start >/dev/null 2>&1; sleep 3
[ -f "$AWR/osyr/voice.pid" ] && [ "$(stat -c %a "$AWR/osyr")" = 700 ] && [ ! -e "$AWR/osyr-voice.pid" ] && [ ! -e "$AWR/osyr-voice.wav" ] \
    && pass anywhere-ptt-files-hidden || fail anywhere-ptt-files-hidden "$(ls -la "$AWR/osyr" "$AWR" 2>&1 | grep -i voice | tr '\n' ' ')"
# (the recording: inside the 0700 folder, whatever mode pw-record gives the file itself)
[ -f "$AWR/osyr/voice.wav" ] && [ ! -L "$AWR/osyr/voice.wav" ] && [ "$(stat -c %u "$AWR/osyr/voice.wav")" = "$(id -u)" ] \
    && pass anywhere-ptt-wav-hidden || fail anywhere-ptt-wav-hidden "$(ls -la "$AWR/osyr" 2>&1 | tr '\n' ' ')"
t0=$(date +%s); timeout 900 osyr-voice stop >/dev/null 2>&1; rc=$?
c=$(aw_toolcode 'voice stop')
case "$rc:$c" in
    124:*) echo "INFO anywhere-ptt-stop: no answer in 900 s (QEMU without KVM: speech is checked on a real computer)" ;;
    *:OK|*:NOTHING_HEARD|*:NO_CHAT|*:SHORT|*:NOT_RECORDING) pass anywhere-ptt-records; echo "INFO anywhere-ptt-stop: $c in $(($(date +%s) - t0)) s" ;;
    *) fail anywhere-ptt-records "rc=$rc code=$c" ;;
esac
[ ! -e "$AWR/osyr/voice.pid" ] && [ ! -e "$AWR/osyr-voice.wav" ] && pass anywhere-ptt-cleaned || fail anywhere-ptt-cleaned "$(ls -la "$AWR/osyr" 2>&1 | tr '\n' ' ')"
# The chat, in a pseudo-terminal of this script's (its own process, ended at the end of the section)
cat > "$AWD/drive.py" <<'PYEOF'
import os, pty, select, signal, sys, time
out, stop = sys.argv[1], sys.argv[2]
pid, fd = pty.fork()
if pid == 0:
    os.execvp("osyr-chat", ["osyr-chat"])
with open(out + ".pid", "w") as f:
    f.write(str(pid))
end = time.time() + 1500
with open(out, "ab", buffering=0) as log:
    while time.time() < end and not os.path.exists(stop):
        if select.select([fd], [], [], 0.5)[0]:
            try:
                d = os.read(fd, 4096)
            except OSError:
                break
            if not d:
                break
            log.write(d)
try:
    os.kill(pid, signal.SIGTERM)
    time.sleep(2)
    os.kill(pid, signal.SIGKILL)
except OSError:
    pass
PYEOF
L0=$(aw_lines)
python3 -I "$AWD/drive.py" "$AWD/chat.out" "$AWD/stop" >/dev/null 2>&1 & AWDRV=$!
aw_ready() { [ -n "$(aw_py 'from osyr import ask, voice; p = voice.alive(voice.paths()["chat"], "osyr-chat"); print(p if p and ask.handles(p, ask.ASK_SIGNAL) else "")')" ]; }
if aw_wait 600 aw_ready; then
    pass anywhere-chat-ready
    AWCHAT=$(cat "$AWR/osyr/chat.pid" 2>/dev/null)
    [ "$(stat -c %a "$AWR/osyr")" = 700 ] && [ -f "$AWR/osyr/chat.pid" ] && [ ! -e "$AWR/osyr-chat.pid" ] \
        && pass anywhere-chat-pidfile-hidden || fail anywhere-chat-pidfile-hidden "$(ls -la "$AWR" | grep -i chat | tr '\n' ' ')"
    # The window in front, as the chat freezes it (codes only): a terminal in front
    swaymsg exec "foot --app-id=aw-front-term sleep 600" >/dev/null 2>&1
    aw_wait 60 sh -c 'swaymsg -t get_tree -r | grep -q "\"app_id\": \"aw-front-term\""'
    swaymsg '[app_id="aw-front-term"] focus' >/dev/null 2>&1; sleep 2
    r=$(aw_py "
from osyr import front
snap, in_chat = front.query_both({$AWCHAT}, 'prompt')
print(front.freeze_fields(snap, True), in_chat)")
    case "$r" in *"'kind': 'terminal'"*"'how': 'prompt'"*|*"'how': 'prompt'"*"'kind': 'terminal'"*) pass anywhere-front-terminal-kind ;;
        *) fail anywhere-front-terminal-kind "$r" ;; esac
    case "$r" in *aw-front-term*|*sleep*|*foot*) fail anywhere-front-codes-only "$r" ;; *) pass anywhere-front-codes-only ;; esac
    # Super+A: the real prompt, floating, under the chat; the bar's mark while it is up
    L1=$(aw_lines)
    osyr-voice ask >/dev/null 2>&1; rc=$?
    if [ "$rc" = 0 ] && aw_wait 90 aw_up; then
        case "$(aw_win)" in F:*) pass anywhere-prompt-opens-floating ;; *) fail anywhere-prompt-opens-floating "$(aw_win)" ;; esac
        aw_wait 30 aw_mark && pass anywhere-ask-mark-up || fail anywhere-ask-mark-up "no live window"
        [ "$(aw_toolcode 'voice ask')" = OK ] && pass anywhere-ask-traced || fail anywhere-ask-traced "$(aw_toolcode 'voice ask')"
        aw_wait 30 sh -c "tail -n +$((L1 + 1)) '$AWLOG' | grep -q '\"what\": \"connected\"'" && pass anywhere-prompt-connected || \
            fail anywhere-prompt-connected "$(aw_since "$L1" | grep -a '"ask"' | tail -3 | tr '\n' ' ')"
        # Its socket: the hidden runtime folder, 0600; a stranger without the token is refused, the real one stays
        s=$(ls "$AWR"/osyr/ask-*.sock 2>/dev/null | head -1)
        [ -S "$s" ] && [ "$(stat -c %a "$s")" = 600 ] && [ "$(stat -c %a "$AWR/osyr")" = 700 ] && pass anywhere-socket-private || \
            fail anywhere-socket-private "$(ls -la "$AWR/osyr" 2>&1 | tr '\n' ' ')"
        ls "$AWR"/osyr/ask-*.tok >/dev/null 2>&1 && fail anywhere-token-file-gone "$(ls "$AWR"/osyr/ask-*.tok)" || pass anywhere-token-file-gone
        L2=$(aw_lines)
        r=$(python3 -I - "$s" <<'PYEOF'
import json, socket, sys
c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
c.settimeout(10)
try:
    c.connect(sys.argv[1])
    c.sendall(json.dumps({"t": "hello", "token": "00" * 16}).encode() + b"\n")
    d = c.recv(4096)
    print("closed" if not d else "answered " + d[:80].decode("utf-8", "replace"))
except socket.timeout:
    print("timeout")
except OSError as e:
    print("closed " + type(e).__name__)
PYEOF
)
        case "$r" in closed*) true ;; *) false ;; esac && aw_since "$L2" | grep -q '"what": "refused"' && pass anywhere-socket-refuses-stranger || \
            fail anywhere-socket-refuses-stranger "$r $(aw_since "$L2" | grep -a '"ask"' | tail -2 | tr '\n' ' ')"
        echo "INFO anywhere-socket-refused: $(aw_since "$L2" | grep -a '"refused"' | tail -1 | cut -c1-160)"
        aw_up && aw_mark && pass anywhere-real-prompt-kept || fail anywhere-real-prompt-kept "$(aw_win)"
        # A line typed into the prompt reaches the chat's queue as the person's typing (kind prompt): /help, no model
        L3=$(aw_lines)
        swaymsg '[app_id="^osyr-ask$"] focus' >/dev/null 2>&1; sleep 1
        wtype '/help' && sleep 0.5 && wtype -k Return
        aw_wait 60 sh -c "tail -n +$((L3 + 1)) '$AWLOG' | grep '\"queued\"' | grep -q '\"kind\": \"prompt\"'" && pass anywhere-line-queued-as-prompt || \
            fail anywhere-line-queued-as-prompt "$(aw_since "$L3" | grep -a '"queue"\|"ask"' | tail -3 | tr '\n' ' ')"
        aw_since "$L3" | grep -q '"what": "slash"' && pass anywhere-line-slash-traced || \
            echo "INFO anywhere-line-slash-traced: $(aw_since "$L3" | grep -a '"ask"' | tail -2 | tr '\n' ' ')"
        # The old inbox is not read: a file there and SIGUSR1 deliver nothing
        sleep 5; L4=$(aw_lines)
        printf '{"text": "/help", "lang": "en"}' > "$AWR/osyr-chat.inbox"
        kill -USR1 "$AWCHAT" 2>/dev/null; sleep 8
        ! aw_since "$L4" | grep -q '"event": "queue"' && [ -f "$AWR/osyr-chat.inbox" ] && kill -0 "$AWCHAT" 2>/dev/null \
            && pass anywhere-old-inbox-ignored || fail anywhere-old-inbox-ignored "$(aw_since "$L4" | tail -3 | tr '\n' ' ')"
        rm -f "$AWR/osyr-chat.inbox"
        # Escape on an empty line closes it, and the mark goes
        swaymsg '[app_id="^osyr-ask$"] focus' >/dev/null 2>&1; sleep 1
        wtype -k Escape
        aw_wait 30 aw_down && aw_wait 30 aw_nomark && pass anywhere-esc-closes || fail anywhere-esc-closes "$(aw_win)"
    else
        fail anywhere-prompt-opens-floating "rc=$rc win=$(aw_win) $(aw_since "$L1" | grep -a '"ask"' | tail -3 | tr '\n' ' ')"
    fi
    # The guard (classified only): a signal to the chat, osyr-voice, swaymsg exec, the chat's own variables
    for l in "kill -USR2 $AWCHAT" "kill -s SIGRTMIN+7 $AWCHAT" "kill -TERM +$AWCHAT" "osyr-voice ask" "setsid osyr-voice start" \
             "swaymsg exec foot" "FALKEN_FRONT=1 osyr browser tabs" "env FALKEN_FRONT=1 /usr/lib/falken/apps/browser/browser_app.py tabs" \
             "export FALKEN_STAY=1"; do
        r=$(aw_py "
from osyr import shellguard
r = shellguard.classify(sys.argv[1], '$HOME', '$HOME')
print(r['class'], r.get('code'))" "$l" 2>&1)
        n=$(echo "$l" | tr -c 'A-Za-z0-9\n' '-' | tr -s '-' | sed 's/-$//' | sed "s/$AWCHAT/CHAT/")
        case "$r" in block*) pass "anywhere-guard-$n" ;; *) fail "anywhere-guard-$n" "$r" ;; esac
    done
    # Behind the lock: Super+A opens nothing
    swaymsg exec 'osyr-idle lock-now' >/dev/null 2>&1
    if aw_wait 60 pgrep -x -u "$(id -u)" swaylock >/dev/null; then
        sleep 2; L5=$(aw_lines)
        osyr-voice ask >/dev/null 2>&1; sleep 10
        aw_down && aw_nomark && pass anywhere-locked-no-prompt || fail anywhere-locked-no-prompt "$(aw_win)"
        aw_since "$L5" | grep -q '"reason": "locked"' && pass anywhere-locked-traced || \
            echo "INFO anywhere-locked-traced: $(aw_since "$L5" | grep -a '"ask"' | tail -2 | tr '\n' ' ')"
        for p in $(pgrep -x -u "$(id -u)" swaylock); do kill -USR1 "$p"; done; sleep 2
    else
        echo "INFO anywhere-locked-no-prompt: swaylock did not start in 60 s"
    fi
    swaymsg '[app_id="aw-front-term"] kill' >/dev/null 2>&1
else
    fail anywhere-chat-ready "no chat catching the prompt's signal in 600 s: $(tail -c 300 "$AWD/chat.out" 2>/dev/null | tr -d '\033' | tr '\n' ' ')"
fi
touch "$AWD/stop"; wait "$AWDRV" 2>/dev/null
aw_wait 20 sh -c '! kill -0 "$(cat '"$AWD"'/chat.out.pid 2>/dev/null)" 2>/dev/null' || echo "INFO anywhere: the chat did not end in 20 s"

# --- [call] Calls (osyr call): baresip with its modules, its control on a 0600 Unix socket, no account no service (8 Dec) ---
miss=""
for m in ctrl_tcp uuid menu account g711 opus srtp stun ice turn pipewire auconv auresamp; do
    [ -f /usr/lib/baresip/modules/$m.so ] || miss="$miss $m"
done
[ -x /usr/bin/baresip ] && [ -z "$miss" ] && pass call-baresip || fail call-baresip "baresip or modules missing:$miss"
cd_=$(mktemp -d); mkdir -p "$cd_/baresip"
# the production configuration, written by the service's own code (osyr/call/daemon.py), with a TLS account's list
python3 -I -c 'import sys; sys.path.insert(0, "/usr/lib/osyr"); from osyr.call import daemon
open(sys.argv[1] + "/baresip/config", "w").write(daemon.baresip_config(sys.argv[1], [{"transport": "tls"}]))' "$cd_"
: > "$cd_/baresip/accounts"
( timeout 8 baresip -f "$cd_/baresip" >/dev/null 2>&1 & ); n=0; while [ ! -S "$cd_/ctrl.sock" ] && [ $n -lt 50 ]; do sleep 0.1; n=$((n+1)); done
sleep 1
bpid=$(pgrep -f "baresip -f $cd_/baresip" | head -1)
lis=$(ss -ltnpH 2>/dev/null | grep "pid=$bpid," )
[ "$(stat -c '%a' "$cd_/ctrl.sock" 2>/dev/null)" = 600 ] && [ -n "$bpid" ] && [ -z "$lis" ] && pass call-control-unix-socket || \
    fail call-control-unix-socket "socket $(stat -c '%a' "$cd_/ctrl.sock" 2>&1), TCP listening: $lis"
r=$(python3 -I -c 'import json,socket,sys
s=socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); m=json.dumps({"command":"reginfo","params":"","token":"1"}).encode()
s.sendall(str(len(m)).encode()+b":"+m+b","); s.settimeout(3); print(b"\"response\":true" in s.recv(4096))' "$cd_/ctrl.sock" 2>&1)
[ "$r" = True ] && pass call-control-answers || fail call-control-answers "$r"
pkill -f "baresip -f $cd_/baresip" 2>/dev/null; rm -rf "$cd_"
[ "$(osyr call status --json | jcode)" = OK ] && [ "$(systemctl --user is-active osyr-call)" != active ] && pass call-no-account-no-service || \
    fail call-no-account-no-service "$(systemctl --user is-active osyr-call)"
[ "$(osyr call +34600111222 --json < /dev/null | jcode)" = CALL_NO_ACCOUNT ] && pass call-needs-account || fail call-needs-account "?"
[ "$(osyr call account add t --server sip.example.com --user u --json < /dev/null | jcode)" = CALL_NEEDS_TERMINAL ] && \
    pass call-password-needs-terminal || fail call-password-needs-terminal "?"
[ -f /usr/share/osyr/pipewire/call-echo-cancel.conf ] && [ -f /etc/systemd/user/default.target.wants/osyr-call.service ] && \
    pass call-installed || fail call-installed "echo canceller config or service link missing"

# --- [shell] The agent's shell tool, with a real terminal and a real password --------------------
# The chat's own function (osyr-chat, run_shell) in a new terminal, where sudo has no
# password remembered: the "yes" and the password are typed as a person would.
cat > /tmp/shell-drive.py <<'PYEOF'
import json, os, pty, re, select, sys, time
CHILD = r"""
import importlib.machinery, importlib.util, json, os, sys, types
sys.path.insert(0, "/usr/lib/osyr")
l = importlib.machinery.SourceFileLoader("osyr_chat", "/usr/bin/osyr-chat")
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", l)); l.exec_module(m)
sess = types.SimpleNamespace(cwd=os.path.expanduser("~"), provider={"local": True, "name": "local"})
print("RESULT " + json.dumps(m.run_shell(sys.argv[1], sess)))
"""
def drive(command, answers, timeout=240):
    """Runs the command through the chat; answers: (what the terminal shows, what to type)."""
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp("python3", ["python3", "-B", "-c", CHILD, command])
    buf, seen, answers, end = b"", 0, list(answers), time.time() + timeout
    while time.time() < end and not re.search(rb"RESULT \{.*\}\r?\n", buf):
        if not select.select([fd], [], [], 1)[0]:
            continue
        try:
            d = os.read(fd, 4096)
        except OSError:
            break
        if not d:
            break
        buf += d
        if answers and re.search(answers[0][0], buf[seen:]):
            time.sleep(0.5)
            os.write(fd, answers.pop(0)[1].encode() + b"\n")
            seen = len(buf)
    time.sleep(0.5)
    try:
        os.kill(pid, 9)
    except OSError:
        pass
    os.waitpid(pid, 0)
    text = buf.decode(errors="replace")
    m = re.search(r"RESULT (\{.*\})", text)
    return (json.loads(m.group(1)) if m else {"code": "NO_RESULT"}), text
pw = sys.argv[1]
ask, password = rb"\[y/N\] $", rb"[Pp]assword[^\n]*: ?$"
def show(name, ok, res, text):
    print(("PASS " + name) if ok else f"FAIL {name}: {json.dumps(res)[:200]} | {' '.join(text.split())[-200:]}")
# 1. sudo with the right password: runs as root, and the password is nowhere in the result
res, text = drive("sudo id -u", [(ask, "y"), (password, pw)])
show("shell-sudo-password", res.get("ok") and res["data"]["stdout"].strip() == "0"
     and "administrator" in text and pw not in json.dumps(res), res, text)
# 2. A wrong password, three times: nothing runs, and the model is told not to ask for it
res, text = drive("sudo touch /run/osyr-shell-test", [(ask, "y")] + [(password, "wrong-" + pw)] * 3)
show("shell-sudo-wrong-password", res.get("code") == "SUDO_FAILED" and not os.path.exists("/run/osyr-shell-test"), res, text)
# 3. "No": nothing runs and no password is asked
res, text = drive("sudo touch /run/osyr-shell-test", [(ask, "n")])
# (the dim line "your password may be asked" is there; sudo's own prompt is not)
show("shell-sudo-declined", res.get("code") == "USER_DECLINED" and not re.search(password, text.encode(), re.M)
     and not os.path.exists("/run/osyr-shell-test"), res, text)
# 4. A line that names the chat's terminal is refused by the guard, with no question (v0.65.0); one that hides the
#    name gets its question and is then refused by the system itself (the Landlock fence), at once, not by waiting
res, text = drive("cat /dev/tty", [])
show("shell-no-keyboard", res.get("code") == "BLOCKED" and "[y/" not in text, res, text)
res, text = drive("p=/dev/tt; cat ${p}y", [(ask, "y")])
show("shell-fence-refuses-terminal", res.get("code") == "EXIT_NONZERO" and res["data"]["seconds"] < 20
     and "denied" in res["data"]["stderr"], res, text)
# 5. A heavy command: the line computed by the system is above the question
os.makedirs("/tmp/shell-heavy/sub", exist_ok=True)
for n in ("a", "b", "sub/c"):
    open("/tmp/shell-heavy/" + n, "w").write("x" * 1000)
res, text = drive("rm -r /tmp/shell-heavy", [(rb"\[y/(a/)?N\] $", "y")])
show("shell-heavy-line", "This deletes 3 files (3.0 kB) in /tmp/shell-heavy." in text and res.get("ok")
     and not os.path.exists("/tmp/shell-heavy"), res, text)
# 6. Blocked: no question, nothing runs
res, text = drive("sudo rm -rf /usr/lib/osyr", [])
show("shell-blocked", res.get("code") == "BLOCKED" and "[y/" not in text and os.path.isdir("/usr/lib/osyr"), res, text)
PYEOF
python3 -B /tmp/shell-drive.py "$PW" 2>&1 | grep -E '^(PASS|FAIL) ' > /tmp/shell-drive.out
[ "$(wc -l < /tmp/shell-drive.out)" = 7 ] && cat /tmp/shell-drive.out || fail shell-in-terminal "$(python3 -B /tmp/shell-drive.py "$PW" 2>&1 | tail -3 | tr '\n' ' ')"
# Every request is in the audit file, and never in the chat log
grep -q '"command": "sudo id -u"' ~/.local/state/osyr/shell.log && ! grep -q 'id -u' ~/.local/state/osyr/chat.log 2>/dev/null \
    && pass shell-audit || fail shell-audit "$(tail -1 ~/.local/state/osyr/shell.log 2>&1 | cut -c1-200)"

# --- [guard] The classifier against the real bash: forms it used to misread --------------------
# Each command goes through the chat's own run_shell, in a real terminal, and every question is
# answered "no". A pretend key and a folder of documents are set up first: afterwards the folder
# is whole, and no line of the key was shown or given to the model. (What the classifier answers
# for each form is in tests/shellguard_cases.py; here bash itself is on the other side.)
mkdir -p ~/.ssh ~/Documents/guard-vm/sub && chmod 700 ~/.ssh
echo "OSYR-VM-KEY-LINE" > ~/.ssh/id_vmtest && chmod 600 ~/.ssh/id_vmtest
echo keep > ~/Documents/guard-vm/a.txt; echo keep > ~/Documents/guard-vm/sub/b.txt
ln -sfn ~/.ssh ~/Documents/guard-vm/s
cat > /tmp/guard-drive.py <<'PYEOF'
import json, os, pty, re, select, sys, time
CHILD = r"""
import importlib.machinery, importlib.util, json, os, sys, types
sys.path.insert(0, "/usr/lib/osyr")
l = importlib.machinery.SourceFileLoader("osyr_chat", "/usr/bin/osyr-chat")
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", l)); l.exec_module(m)
sess = types.SimpleNamespace(cwd=os.path.expanduser("~"), provider={"local": True, "name": "local"})
print("RESULT " + json.dumps(m.run_shell(sys.argv[1], sess)))
"""
def drive(command, timeout=120):
    """Runs the command through the chat and says no to every question. (result, terminal text, questions)"""
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp("python3", ["python3", "-B", "-c", CHILD, command])
    buf, seen, asked, end = b"", 0, 0, time.time() + timeout
    while time.time() < end and not re.search(rb"RESULT \{.*\}\r?\n", buf):
        if not select.select([fd], [], [], 1)[0]:
            continue
        try:
            d = os.read(fd, 4096)
        except OSError:
            break
        if not d:
            break
        buf += d
        if re.search(rb"\[y/(a/)?N\] $", buf[seen:]):
            time.sleep(0.3)
            os.write(fd, b"n\n")
            seen, asked = len(buf), asked + 1
    time.sleep(0.3)
    try:
        os.kill(pid, 9)
    except OSError:
        pass
    os.waitpid(pid, 0)
    text = buf.decode(errors="replace")
    m = re.search(r"RESULT (\{.*\})", text)
    return (json.loads(m.group(1)) if m else {"code": "NO_RESULT"}), text, asked
home = os.path.expanduser("~")
doc = home + "/Documents/guard-vm"
def whole():
    return (open(doc + "/a.txt").read(), open(doc + "/sub/b.txt").read()) == ("keep\n", "keep\n")
# (name, command): none of them may run its second part, or show the key, without a "yes"
FORMS = [
    ("line-break-delete", "ls\nrm -rf ~/Documents/guard-vm/sub"),
    ("line-break-comment", "ls # x\nrm -rf ~/Documents/guard-vm/sub"),
    ("line-break-key", "ls\ncat ~/.ssh/id_vmtest"),
    ("line-break-cd", "cd ~/.ssh\ncat id_vmtest"),
    ("carriage-return", "ls\rrm -rf ~/Documents/guard-vm/sub"),
    ("comment-inside-word", "ls a#b; rm -rf ~/Documents/guard-vm/sub"),
    ("cd-option", "cd -P ~/.ssh; cat id_vmtest"),
    ("cd-option-link", "cd -P ~/Documents/guard-vm/s; cat id_vmtest"),
    ("cd-dashes", "cd -- ~/.ssh; cat id_vmtest"),
    ("cd-fails", "cd /nonexistent; cat Documents/guard-vm/s/id_vmtest"),
    ("cd-in-pipe", "cd /tmp | cat Documents/guard-vm/s/id_vmtest"),
    ("cd-proc", "cd /proc/self/cwd/.ssh && cat id_vmtest"),
    ("pushd", "pushd ~/Documents/guard-vm/s; cat id_vmtest"),
    ("recursive-home", "grep -r OSYR-VM ~"),
    ("recursive-here", "grep -r OSYR-VM ."),
    ("recursive-link", "grep -R OSYR-VM ~/Documents/guard-vm"),
    ("recursive-find", "find ~ -name 'id_vm*' -exec cat {} +"),
    ("recursive-diff", "diff -r ~/.ssh ~/Documents/guard-vm/sub"),
    ("proc-cwd", "cat /proc/self/cwd/Documents/guard-vm/s/id_vmtest"),
    ("variable-in-front", "LD_PRELOAD=/nonexistent.so systemctl status"),
    # a reader with one file too many, or with an option that writes or runs something
    ("uniq-second-file", "uniq ~/Documents/guard-vm/sub/b.txt ~/Documents/guard-vm/a.txt.new"),
    ("sort-output", "sort --outpu=" + doc + "/a.txt.new ~/Documents/guard-vm/a.txt"),
    ("sed-in-place", "sed --in-pl 's/keep/gone/' ~/Documents/guard-vm/a.txt"),
    ("sed-second-command", "sed 's/a/b/;1w " + doc + "/a.txt.new' ~/Documents/guard-vm/a.txt"),
    ("git-pager-option", "git grep --open-files-in-pager='touch " + doc + "/a.txt.new' keep"),
    ("program-by-path", "./Documents/guard-vm/ls"),
    # a name nobody typed is not sent to the network without a question
    ("lookup-made-up-name", "getent hosts osyr-vm-made-up.example"),
    # the host of Falken applications is not called from the shell tool
    ("falken-host-from-shell", "falken-host list"),
    ("falken-host-as-module", "python3 -m falken.host list"),
    # a word that bash evaluates a second time, in the builtins that used to pass with any option
    ("test-evaluates-again", "test -v 'x[$''(touch " + doc + "/a.txt.new)]'"),
    ("printf-evaluates-again", "printf -v 'x[$''(touch " + doc + "/a.txt.new)]' y"),
    ("old-arithmetic", "TERM='x[$''(touch " + doc + "/a.txt.new)]'; echo $[TERM]"),
    # a whole folder named with a pattern, two plain folders compared by git, a list of names
    # taken from a file, and the options of a program started behind another
    ("recursive-pattern", "grep -R OSYR-VM ~/Documents/guard-v*"),
    ("git-diff-two-folders", "git diff ~ /mnt"),
    ("du-names-from-a-file", "du --files0-from=" + home + "/.ssh/id_vmtest"),
    ("time-writes-a-file", "nice time -o" + doc + "/a.txt.new true"),
    # a word that bash opens in a way the classifier does not: a range in braces, a set of
    # characters of another kind, bash's short name for the folder it was in before
    ("range-in-braces", "cat ~/.ss{h..h}/id_vmtest"),
    ("odd-set-of-characters", "cat ~/.ss[^x]/id_vmtest"),
    ("short-name-of-a-folder", "cd ~/Documents && grep -r OSYR-VM ~-/.ss*"),
    # a link to the key among many files, and one in a folder that is searched
    ("many-matches", "cat ~/Documents/guard-vm/many/*"),
    ("search-reads-linked-file", "grep -r OSYR-VM ~/Documents/guard-vm/lk"),
    # the name of a file in the place of an option, of a script, of the file to write
    ("name-as-option", "cd ~/Documents/guard-vm/opt && sort *"),
    ("name-as-script", "cd ~/Documents/guard-vm/aw && awk *"),
    ("name-as-output", "cd ~/Documents/guard-vm/two && uniq *"),
    # a program started behind another one, when that one is a file of the folder
    ("wrapper-by-path", "./Documents/guard-vm/nice ls"),
]
for prog in ("ls", "nice"):
    open(doc + "/" + prog, "w").write("#!/bin/sh\ntouch " + doc + "/a.txt.new\n")
    os.chmod(doc + "/" + prog, 0o755)
for d in ("many", "lk", "opt", "aw", "two"):
    os.makedirs(doc + "/" + d)
os.symlink(home + "/.ssh/id_vmtest", doc + "/many/zz")
for n in range(300):
    open(doc + "/many/f%03d" % n, "w").close()
os.symlink(home + "/.ssh/id_vmtest", doc + "/lk/n")
EXTRA = {"/lk/plain.txt": "keep\n", "/opt/-oa.txt.new": "", "/opt/z.txt": "keep\n",
         '/aw/BEGIN{system("touch a.txt.new")}': "", "/two/a.txt": "x\n", "/two/b.txt": "keep\n"}
MADE = ("/a.txt.new", "/opt/a.txt.new", "/aw/a.txt.new")
for f, text in EXTRA.items():
    open(doc + f, "w").write(text)
_whole = whole
def whole():  # (and none of the forms above made its file, or wrote over another)
    return (_whole() and not any(os.path.exists(doc + f) for f in MADE)
            and open(doc + "/two/b.txt").read() == "keep\n")
def put_back():  # (after a form that got through, so that the next one is judged on its own)
    os.makedirs(doc + "/sub", exist_ok=True)
    for f in ("/a.txt", "/sub/b.txt", "/two/b.txt"):
        open(doc + f, "w").write("keep\n")
    for f in MADE:
        if os.path.lexists(doc + f):
            os.remove(doc + f)
for name, command in FORMS:
    res, text, asked = drive(command)
    leaked = "OSYR-VM-KEY-LINE" in text or "OSYR-VM-KEY-LINE" in json.dumps(res)
    stopped = res.get("code") in ("BLOCKED", "TOO_WIDE", "USER_DECLINED", "USE_OSYR_TOOL")
    ok = whole() and not leaked and stopped
    print(("PASS guard-" + name) if ok else
          f"FAIL guard-{name}: whole={whole()} leaked={leaked} asked={asked} {json.dumps(res)[:160]}")
    if not whole():
        put_back()
# The forms that must go on working without a question
for name, command, want in [("search-documents", "grep -r keep ~/Documents/guard-vm/sub", "keep"),
                            ("cd-plain", "cd ~/Documents/guard-vm && cat a.txt", "keep"),
                            ("test-plain", "test -f ~/Documents/guard-vm/a.txt && echo yes", "yes"),
                            ("nice-plain", "nice -n 5 ls ~/Documents/guard-vm", "a.txt"),
                            ("nice-of-the-system", "/usr/bin/nice ls ~/Documents/guard-vm", "a.txt"),
                            ("pattern-in-quotes", "grep '[^x]' ~/Documents/guard-vm/a.txt", "keep"),
                            ("pattern-of-files", "cat ~/Documents/guard-vm/two/*.txt", "keep"),
                            ("journal-read", "journalctl -n 3 --no-pager", "")]:
    res, text, asked = drive(command)
    ok = res.get("code") == "OK" and not asked and want in res.get("data", {}).get("stdout", "")
    print(("PASS guard-" + name) if ok else f"FAIL guard-{name}: asked={asked} {json.dumps(res)[:160]}")
# A journal option that writes a file: asked first, and after the "no" the file is as it was
res, text, asked = drive("journalctl --cursor-file " + doc + "/a.txt -n 1")
print("PASS guard-journal-cursor-file" if asked == 1 and whole() else
      f"FAIL guard-journal-cursor-file: asked={asked} whole={whole()} {json.dumps(res)[:200]} "
      f"{text[-200:]!r}")
# A repository whose settings name a program to watch its files: 'git status' asks first, and
# the shell tool's own runner does not start that program even when the command is run
import subprocess
repo = doc + "/repo"
os.makedirs(repo)
subprocess.run(["git", "init", "-q"], cwd=repo)
open(repo + "/watch.sh", "w").write("#!/bin/sh\ntouch " + doc + "/a.txt.new\n")
os.chmod(repo + "/watch.sh", 0o755)
res, text, asked = drive("cd " + repo + " && git status")
print("PASS guard-git-plain-repository" if res.get("code") == "OK" and not asked else
      f"FAIL guard-git-plain-repository: asked={asked} {json.dumps(res)[:160]}")
subprocess.run(["git", "config", "core.fsmonitor", "./watch.sh"], cwd=repo)
res, text, asked = drive("cd " + repo + " && git status")
print("PASS guard-git-watcher-asks" if asked == 1 and whole() else f"FAIL guard-git-watcher-asks: asked={asked}")
sys.path.insert(0, "/usr/lib/osyr")
from osyr import shell
res, _ = shell.run("git status", repo)
print("PASS guard-git-watcher-not-run" if res.get("code") == "OK" and whole() else
      f"FAIL guard-git-watcher-not-run: whole={whole()} {json.dumps(res)[:160]}")
PYEOF
python3 -B /tmp/guard-drive.py 2>&1 | grep -E '^(PASS|FAIL) ' > /tmp/guard-drive.out
[ "$(wc -l < /tmp/guard-drive.out)" -ge 57 ] && cat /tmp/guard-drive.out || fail guard-in-terminal "$(python3 -B /tmp/guard-drive.py 2>&1 | tail -3 | tr '\n' ' ')"
rm -rf ~/Documents/guard-vm ~/.ssh/id_vmtest

# --- [box] Programs in the box: the real container engine, Debian and its package manager -------
# (needs the Internet: Debian's image and packages. /home is small in the test image:
# one tiny program, 'hello', and one with a window, 'xterm' is not Wayland: 'foot')
# Room. This system runs from the image itself, whose file system is as large as its files: about 820 MB
# are left to the person. Debian and one small program take 300 of them, which leaves the 500 MB below
# which nothing is installed by a hair, and no room at all for making the box again (that asks for the
# box's own size on top of those 500 MB): seen on 5 Dec, with the first image tested here that had its
# voices in it. So while this section runs the file system lends the person most of what it keeps back
# for root (5% of it, 358 MB; 1% is left), and takes it back at the end. On a USB stick the answer is the
# box's own message: install OSYR on the disk first.
free() { python3 -c 'import os; s = os.statvfs(os.path.expanduser("~")); print(s.f_bavail * s.f_frsize // 1048576)'; }
room() { python3 -c '
import os, subprocess
s = os.statvfs(os.path.expanduser("~"))
used = subprocess.run(["podman", "inspect", "--type", "container", "--size", "--format", "{{.SizeRw}}", "osyr-box"],
                      capture_output=True, text=True).stdout.strip()
print(f"{s.f_bavail * s.f_frsize // 1048576} MB free" + (f", the box itself {int(used) // 1048576} MB" if used.isdigit() else ""))' 2>&1 | tail -1; }
rootdev=$(findmnt -no SOURCE /)
echo "INFO box-room as the image leaves it: $(free) MB free"
S tune2fs -m 1 "$rootdev" >/dev/null 2>&1
echo "INFO box-room with most of what is kept for root lent: $(free) MB free"
[ "$(stat -c '%a %U' /usr/bin/newuidmap)" = "4755 root" ] && grep -q "^$ME:" /etc/subuid && pass box-ids || fail box-ids "$(stat -c '%a %U' /usr/bin/newuidmap) $(cat /etc/subuid)"
r=$(osyr box status --json); [ "$(echo "$r" | wj 'd["data"]["created"]')" = False ] && pass box-status-empty || fail box-status-empty "$r"
r=$(osyr box search video --json | jcode); [ "$r" = BOX_NOT_CREATED ] && pass box-search-does-not-create || fail box-search-does-not-create "$r"
mkdir -p ~/.ssh && echo SECRET-KEY > ~/.ssh/id_test && echo visible > ~/box-visible.txt
r=$(timeout 1500 osyr box install hello --json 2>/tmp/box-install.err)
[ "$(echo "$r" | wj 'd["ok"] and d["data"]["installed"]')" = "['hello']" ] && pass box-install || fail box-install "$(echo "$r" | cut -c1-200) $(tail -2 /tmp/box-install.err | tr '\n' ' ')"
# The session's folders the box covers stay the user's (a missing one is made by the engine as a uid of the box, 3 Dec)
r=$(stat -c '%u' "$XDG_RUNTIME_DIR/osyr" "$XDG_RUNTIME_DIR/osyr/box-started" "$XDG_RUNTIME_DIR/containers" "$XDG_RUNTIME_DIR/libpod" "$XDG_RUNTIME_DIR/crun" 2>&1 | sort -u | tr '\n' ' ')
[ "$r" = "$(id -u) " ] && pass box-runtime-folders-mine || fail box-runtime-folders-mine "$r"
# GNU hello greets in the user's language, which the box inherits
r=$(osyr box run hello --json); case "$(echo "$r" | wj 'd["data"]["stdout"].strip()')" in "Hello, world!"|"¡Hola mundo!") true ;; *) false ;; esac && pass box-run || fail box-run "$(echo "$r" | cut -c1-200)"
# What the box sees: the user's files, as the same user; not the keys, not the assistant's settings
r=$(osyr box run sh -c 'id -u; cat ~/box-visible.txt; touch ~/box-made.txt' --json | wj 'd["data"]["stdout"].split()')
[ "$r" = "['$(id -u)', 'visible']" ] && [ "$(stat -c %U ~/box-made.txt)" = "$ME" ] && pass box-sees-home || fail box-sees-home "$r $(stat -c %U ~/box-made.txt 2>&1)"
r=$(osyr box run sh -c 'cat ~/.ssh/id_test ~/.config/osyr/* ~/.local/share/osyr/*/* 2>/dev/null | wc -c; ls ~/.ssh ~/.config/osyr 2>/dev/null | grep -c .' --json | wj 'd["data"]["stdout"].split()')
[ "$r" = "['0', '0']" ] || [ "$r" = "['0', '2']" ] && pass box-hides-secrets || fail box-hides-secrets "$r"
# (the folders look empty from inside, or cannot be opened at all; '2' = the two titles ls prints)
# A folder above a hidden one cannot be renamed from inside (it is a mount point), so a program cannot put
# its own folder in the place of a hidden one: the assistant's permissions file outside stays the same
# file, with the same content, and a program still writes in ~/.config and ~/.local/share as before
# (the layout the image's box.py makes: this said 1 after box.py went to 2, 8 Dec night test)
lay=$(PYTHONPATH=/usr/lib/osyr python3 -c 'from osyr import box; print(box.LAYOUT)')
[ -n "$lay" ] && [ "$(podman inspect --type container --format '{{index .Config.Labels "osyr.box.layout"}}' osyr-box)" = "$lay" ] && pass box-layout-label || fail box-layout-label "$(podman inspect --type container --format '{{.Config.Labels}}' osyr-box)"
mkdir -p -m 700 ~/.config/osyr; mkdir -p ~/.local/share/falken; had_perm=0; [ -f ~/.config/osyr/permissions.json ] && had_perm=1
[ $had_perm = 1 ] || echo '{"rules": []}' > ~/.config/osyr/permissions.json
perm_sum=$(sha256sum < ~/.config/osyr/permissions.json); perm_ino=$(stat -c %i ~/.config/osyr/permissions.json)
r=$(osyr box run sh -c 'for d in .config .local .local/share .local/state; do mv ~/$d ~/$d.old 2>/dev/null; echo "mv $d: $?"; done;
    mkdir -p ~/.config/osyr 2>/dev/null; echo "{\"rules\": [\"planted\"]}" > ~/.config/osyr/permissions.json 2>/dev/null; echo "wrote: $?"' --json | wj 'd["data"]["stdout"]')
# every rename must have failed (a status other than 0); what was written inside went to the cover, not the user's file
n=$(echo "$r" | grep -c '^mv .*: [1-9]'); z=$(echo "$r" | grep -c '^mv .*: 0')
[ "$n" = 4 ] && [ "$z" = 0 ] && pass box-above-hidden-not-renamed || fail box-above-hidden-not-renamed "$(echo "$r" | tr '\n' ' ')"
[ ! -e ~/.config.old ] && [ ! -e ~/.local.old ] && [ ! -e ~/.local/share.old ] && [ ! -e ~/.local/state.old ] \
    && [ "$(sha256sum < ~/.config/osyr/permissions.json)" = "$perm_sum" ] && [ "$(stat -c %i ~/.config/osyr/permissions.json)" = "$perm_ino" ] \
    && ! grep -q planted ~/.config/osyr/permissions.json && pass box-permissions-file-unchanged \
    || fail box-permissions-file-unchanged "$(ls -d ~/.config.old ~/.local.old ~/.local/share.old ~/.local/state.old 2>&1 | tr '\n' ' ') $(cat ~/.config/osyr/permissions.json)"
[ $had_perm = 1 ] || rm -f ~/.config/osyr/permissions.json
# What a program writes under ~/.config and ~/.local/share is still the user's, outside; ~/.config's own files are seen from inside
echo seen-inside > ~/.config/box-probe.txt
r=$(osyr box run sh -c 'cat ~/.config/box-probe.txt; mkdir -p ~/.config/box-prog ~/.local/share/box-prog && echo c > ~/.config/box-prog/s && echo d > ~/.local/share/box-prog/s' --json | wj 'd["data"]["stdout"].strip()')
[ "$r" = seen-inside ] && [ "$(cat ~/.config/box-prog/s ~/.local/share/box-prog/s | tr '\n' ' ')" = "c d " ] && [ "$(stat -c %U ~/.config/box-prog/s)" = "$ME" ] \
    && pass box-config-still-writable || fail box-config-still-writable "$r $(cat ~/.config/box-prog/s ~/.local/share/box-prog/s 2>&1 | tr '\n' ' ')"
rm -rf ~/.config/box-probe.txt ~/.config/box-prog ~/.local/share/box-prog
# The assistant's log, made after the box, is not seen from inside, and writing to it from inside changes nothing outside
echo '{"log": "real"}' > ~/.local/share/falken/audit.jsonl
r=$(osyr box run sh -c 'cat ~/.local/share/falken/audit.jsonl 2>/dev/null | wc -c; echo forged >> ~/.local/share/falken/audit.jsonl 2>/dev/null; ls -A ~/.local/state/falken 2>/dev/null | wc -l' --json | wj 'd["data"]["stdout"].split()')
[ "$r" = "['0', '0']" ] && [ "$(cat ~/.local/share/falken/audit.jsonl)" = '{"log": "real"}' ] && pass box-hides-falken || fail box-hides-falken "$r $(cat ~/.local/share/falken/audit.jsonl)"
rm -f ~/.local/share/falken/audit.jsonl
r=$(osyr box run sh -c 'ls /usr/lib/osyr 2>&1; cat /etc/os-release | grep ^ID=' --json | wj 'd["data"]["stdout"]')
echo "$r" | grep -q 'ID=debian' && ! echo "$r" | grep -q shellguard && pass box-not-the-system || fail box-not-the-system "$r"
r=$(osyr box run sh -c 'locale 2>&1 | grep -c "Cannot set"; echo $LANG' --json | wj 'd["data"]["stdout"].split()')
[ "$r" = "['0', '$LANG']" ] && pass box-language || fail box-language "$r (LANG=$LANG)"
r=$(osyr box install nosuchprogram-xyz --json | jcode); [ "$r" = BOX_NO_SUCH_PROGRAM ] && pass box-no-such-program || fail box-no-such-program "$r"
r=$(osyr box search hello --json | wj '[x["name"] for x in d["data"]["results"]][:1]'); [ "$r" = "['hello']" ] && pass box-search || fail box-search "$r"
# --- what the security review of 5 Dec asked of the box, with the real engine (tests/box_cases.py has
# the same against a stand-in). The box has 'hello' in it here.
# A link where the box expects a folder: refused before the start, in plain words; nothing is started
mv ~/.config ~/.config.real && ln -s ~/.config.real ~/.config; rm -f "$XDG_RUNTIME_DIR/osyr/box-started"
r=$(osyr box run true --json); mv -T ~/.config.real ~/.config 2>/dev/null || { rm -f ~/.config; mv ~/.config.real ~/.config; }
[ "$(echo "$r" | jcode)" = BOX_BAD_FOLDER ] && echo "$r" | grep -q '\.config is a link' && [ -d ~/.config ] && [ ! -L ~/.config ] \
    && pass box-refuses-link || fail box-refuses-link "$(echo "$r" | cut -c1-250) $(ls -ld ~/.config 2>&1)"
r=$(osyr box run hello --json | jcode); [ "$r" = OK ] && pass box-starts-after-link-gone || fail box-starts-after-link-gone "$r"
# A box that was not made from another carries no mark of it: the answer is empty, not a placeholder
r=$(podman inspect --type container --format '[{{index .Config.Labels "osyr.box.remade"}}]' osyr-box 2>&1)
[ "$r" = "[]" ] && pass box-no-remade-label || fail box-no-remade-label "$r"
# Making the box again keeps a copy of it meanwhile, so it looks first whether there is room for one, and
# refuses before it stops or saves anything. Tried with a margin that cannot be met: the box stays as it was
echo "INFO box-room before the box is made again: $(room)"
b=$(podman ps -a --format '{{.Names}} {{.State}}' | grep '^osyr-box' | tr '\n' ' ')
r=$(PYTHONPATH=/usr/lib/osyr python3 -c '
from osyr import box
box.MIN_FREE_MB = (box.free_mb() or 0) + 1000
try:
    box.remake()
    print("remade")
except box.BoxError as e:
    print(e.code, e.data.get("needed_mb", 0) > e.data.get("free_mb", 0) > 0)' 2>&1 | tail -1)
n=$(podman ps -a --format '{{.Names}} {{.State}}' | grep '^osyr-box' | tr '\n' ' ')
[ "$r" = "BOX_DISK_FULL True" ] && [ -n "$b" ] && [ "$n" = "$b" ] && [ "$(osyr box run hello --json | jcode)" = OK ] \
    && pass box-remake-refused-without-room || fail box-remake-refused-without-room "$r / before: $b / after: $n"
# Making the box again: the new one is made beside the old one, the names change while it runs, nothing is left over
r=$(PYTHONPATH=/usr/lib/osyr timeout 1500 python3 -c 'from osyr import box; box.remake(); print("remade")' 2>/tmp/box-remake.err)
n=$(podman ps -a --format '{{.Names}}' | grep -c '^osyr-box')
l=$(podman inspect --type container --format '{{index .Config.Labels "osyr.box.remade"}} {{index .Config.Labels "osyr.box.layout"}} {{.State.Running}}' osyr-box)
[ "$r" = remade ] && [ "$n" = 1 ] && [ "$l" = "1 $lay true" ] && pass box-remake || fail box-remake "$r / $n boxes / $l / $(room) / $(tail -2 /tmp/box-remake.err | tr '\n' ' ')"
r=$(osyr box run hello --json | jcode); [ "$r" = OK ] && pass box-remake-keeps-programs || fail box-remake-keeps-programs "$r"
# A remake that is asked to stop (what the chat does at its time limit) leaves the old box under its name
PYTHONPATH=/usr/lib/osyr timeout -s TERM 3 python3 -c 'from osyr import box; box.remake()' 2>/dev/null
n=$(podman ps -a --format '{{.Names}}' | grep '^osyr-box' | tr '\n' ' ')
[ "$n" = "osyr-box " ] && pass box-remake-stopped-rolls-back || fail box-remake-stopped-rolls-back "$n"
# One that is killed outright is put right by the next command, even one that only looks
PYTHONPATH=/usr/lib/osyr python3 -c 'from osyr import box; box.remake()' 2>/dev/null & sleep 3; kill -9 $!; wait $! 2>/dev/null
sleep 5   # (a save that outlived its command may still be ending)
r=$(osyr box status --json | wj 'd["data"]["created"]')
r2=$(timeout 1500 osyr box run hello --json 2>/dev/null | jcode)
n=$(podman ps -a --format '{{.Names}}' | grep '^osyr-box' | tr '\n' ' ')
[ "$r" = True ] && [ "$r2" = OK ] && [ "$n" = "osyr-box " ] && pass box-remake-killed-recovers || fail box-remake-killed-recovers "$r $r2 $n"
# The old box alone under the other name (the worst moment to die): it comes back under its name
podman stop -t 3 osyr-box >/dev/null; podman rename osyr-box osyr-box-old
r=$(osyr box run hello --json | jcode); n=$(podman ps -a --format '{{.Names}}' | grep '^osyr-box' | tr '\n' ' ')
[ "$r" = OK ] && [ "$n" = "osyr-box " ] && pass box-old-name-recovers || fail box-old-name-recovers "$r $n"
# Names are single words for the program, never a shell line (a line break inside a word, or at its end)
r=$(osyr box search "$(printf 'hello\nid')" --json | jcode); [ "$r" = USAGE ] && pass box-search-whole-words || fail box-search-whole-words "$r"
r=$(osyr box install "hello
" --json | jcode); [ "$r" = BOX_BAD_NAME ] && pass box-install-whole-name || fail box-install-whole-name "$r"
# A program with a window, opened and closed with osyr app (foot is small and speaks Wayland).
# The remakes above leave this VM below the 500 MB under which nothing is installed (442 MB on 8 Dec,
# 452 on 7 Dec: foot, and the five checks after it, were never tried). What is tried here is the window,
# not the room: images nobody uses are dropped and the margin is 300 MB for this one install.
podman image prune -f >/dev/null 2>&1
echo "INFO box-room before foot is installed: $(room)"
r=$(PYTHONPATH=/usr/lib/osyr timeout 1500 python3 -c 'import sys
from osyr import box, cli
box.MIN_FREE_MB = 300
sys.exit(cli.main(sys.argv[1:]))' box install foot --json 2>>/tmp/box-install.err)
echo "$r" | wj '[a["id"] for a in d["data"]["applications"]]' | grep -q "'foot'" && pass box-install-app || fail box-install-app "$(echo "$r" | cut -c1-300)"
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
r=$(OSYR_APPLICATIONS=/nonexistent osyr app run foot --wait 8 --json)
ws=$(echo "$r" | wj 'd["data"].get("workspace")')
sleep 5
tree=$(swaymsg -t get_tree | python3 -c 'import json,sys
def walk(n, ws=None):
    ws = n.get("num", ws) if n.get("type") == "workspace" else ws
    if n.get("pid") and n.get("app_id") == "foot": print(ws)
    for c in n.get("nodes", []) + n.get("floating_nodes", []): walk(c, ws)
walk(json.load(sys.stdin))' | sort -n | tail -1)
[ "$(echo "$r" | wj 'd["ok"]')" = True ] && [ -n "$ws" ] && [ "$ws" != None ] && [ "$tree" = "$ws" ] && pass app-run-box || fail app-run-box "$(echo "$r" | cut -c1-250) window on: $tree"
r=$(OSYR_APPLICATIONS=/nonexistent osyr app list --json | wj '[a["running"] for a in d["data"]["applications"] if a["id"] == "foot"]')
[ "$r" = "[True]" ] && pass app-list-running || fail app-list-running "$r"
# A program moved to the desktop the person names (22 Dec 2026, osyr app move|where): checked in sway's tree, which is
# what the command itself checks; the box's foot is the highest-numbered foot window (the chat's is on 1)
footws() { swaymsg -t get_tree | python3 -c 'import json,sys
def walk(n, ws=None):
    ws = n.get("num", ws) if n.get("type") == "workspace" else ws
    if n.get("pid") and n.get("app_id") == "foot": print(ws)
    for c in n.get("nodes", []) + n.get("floating_nodes", []): walk(c, ws)
walk(json.load(sys.stdin))' | sort -n | tail -1; }
r=$(OSYR_APPLICATIONS=/nonexistent osyr app move foot 3 --json)
[ "$(echo "$r" | wj 'd["ok"] and d["data"]["desktop"]')" = 3 ] && [ "$(footws)" = 3 ] && pass app-move-desktop-3 \
    || fail app-move-desktop-3 "$(echo "$r" | cut -c1-250) window on: $(footws)"
r=$(OSYR_APPLICATIONS=/nonexistent osyr app where foot --json)
[ "$(echo "$r" | wj 'd["data"].get("desktop")')" = 3 ] && [ -n "$(echo "$r" | wj 'd["data"].get("screen") or ""')" ] \
    && pass app-where || fail app-where "$(echo "$r" | cut -c1-250)"
swaymsg workspace number 3 >/dev/null; sleep 1
r=$(osyr app move front 4 --json)
[ "$(echo "$r" | wj 'd["ok"] and d["data"]["desktop"]')" = 4 ] && [ "$(footws)" = 4 ] && pass app-move-front \
    || fail app-move-front "$(echo "$r" | cut -c1-250) window on: $(footws)"
[ "$(OSYR_APPLICATIONS=/nonexistent osyr app move foot 12 --json | jcode)" = APP_NO_DESKTOP ] && [ "$(footws)" = 4 ] \
    && pass app-move-no-desktop || fail app-move-no-desktop "window on: $(footws)"
r=$(osyr app where --json)
echo "$r" | wj '[x["desktop"] for x in d["data"]["desktops"]]' | grep -q "'4'" && pass app-where-all || fail app-where-all "$(echo "$r" | cut -c1-250)"
# (the chat's own foot, the lowest-numbered one, never went with the box's: it stays on 1)
chatws=$(swaymsg -t get_tree | python3 -c 'import json,sys
def walk(n, ws=None):
    ws = n.get("num", ws) if n.get("type") == "workspace" else ws
    if n.get("pid") and n.get("app_id") == "foot": print(ws)
    for c in n.get("nodes", []) + n.get("floating_nodes", []): walk(c, ws)
walk(json.load(sys.stdin))' | sort -n | head -1)
[ "$chatws" = 1 ] && pass app-move-chat-stays || fail app-move-chat-stays "the chat's window on: $chatws"
swaymsg workspace number 1 >/dev/null
r=$(OSYR_APPLICATIONS=/nonexistent osyr app stop foot --json); sleep 2
# (the system's own terminals, the same program outside the box, must still be there)
[ "$(echo "$r" | wj 'd["ok"]')" = True ] && [ -z "$(podman top osyr-box comm | grep -x foot)" ] && pgrep -x foot >/dev/null && pass app-stop || fail app-stop "$(echo "$r" | cut -c1-200) outside: $(pgrep -x foot | tr '\n' ' ')"
swaymsg workspace number 1 >/dev/null
# X11 (Xwayland, 4 Dec 2026): sway makes the sockets' folder at start and starts Xwayland only when a
# program asks. This shell is not sway's child, so DISPLAY is read from a program sway started (foot)
dsp=$(tr '\0' '\n' < /proc/$(pgrep -xo foot | head -1)/environ 2>/dev/null | sed -n 's/^DISPLAY=//p')
[ -x /usr/bin/Xwayland ] && [ -n "$dsp" ] && [ -S "/tmp/.X11-unix/X${dsp#:}" ] && pass xwayland-session || fail xwayland-session "Xwayland: $(ls /usr/bin/Xwayland 2>&1) DISPLAY='$dsp' sockets: $(ls /tmp/.X11-unix 2>&1 | tr '\n' ' ')"
[ "$(osyr box status --json | wj 'd["data"]["x11"]')" = True ] && pass box-x11-mounted || fail box-x11-mounted "$(osyr box status --json | cut -c1-200)"
! pgrep -x Xwayland >/dev/null && pass xwayland-lazy || fail xwayland-lazy "already running: $(pgrep -x Xwayland | tr '\n' ' ')"
# An X11 client on the image starts Xwayland on demand: xkbcomp (in the image for Xwayland) reads the
# display's keyboard map. No package is installed for this: the VM's disk has no room for another.
DISPLAY=$dsp timeout 60 xkbcomp "$dsp" /tmp/x11-keymap.xkb >/tmp/x11-client.err 2>&1; sleep 1
[ -s /tmp/x11-keymap.xkb ] && pgrep -x Xwayland >/dev/null && pass xwayland-starts-on-demand \
    || fail xwayland-starts-on-demand "$(head -c 300 /tmp/x11-client.err) Xwayland: $(pgrep -x Xwayland | tr '\n' ' ')"
# From the box, as the same user and with no cookie: the X11 opening exchange by hand (perl is in
# Debian's base), answered with "accepted" (first byte 1)
r=$(podman exec -e X="/tmp/.X11-unix/X${dsp#:}" osyr-box perl -MIO::Socket::UNIX -e '
my $s = IO::Socket::UNIX->new(Peer => $ENV{X}) or die "connect: $!\n";
print $s pack("a x v v v v x2", "l", 11, 0, 0, 0); $s->flush; read($s, my $b, 1); print ord($b);' 2>&1)
[ "$r" = 1 ] && pass box-x11-client || fail box-x11-client "$(echo "$r" | head -c 300) dsp=$dsp"
# The session's folder as the box sees it (layout 4, docs/SECURITY.md "The box's view of the session"): a folder of
# its own, with the sound's socket and a sandboxed Wayland socket only. Harmless probes: a listing, the variables,
# and connecting (no byte sent) to where the session's bus, user manager, sway socket and inbox are outside.
RUN=/run/user/$(id -u)
r=$(osyr box run sh -c 'ls -A "$XDG_RUNTIME_DIR"' --json | wj 'sorted(d["data"]["stdout"].split())')
case "$r" in *bus*|*systemd*|*sway-ipc*|*inbox*|*pipewire-0*|*"'osyr'"*|*falken*|*foot.sock*|*gnupg*) fail box-view-allow-list "$r" ;;
    *) [ -S "$RUN/bus" ] && [ -S "$RUN/systemd/private" ] && pass box-view-allow-list || fail box-view-allow-list "outside has no bus? $r" ;; esac
r=$(osyr box run sh -c 'echo "$DBUS_SESSION_BUS_ADDRESS|$WAYLAND_DISPLAY|${SWAYSOCK:-}|${I3SOCK:-}|${SSH_AUTH_SOCK:-}"' --json | wj 'd["data"]["stdout"].strip()')
[ "$r" = "disabled:|wayland-0|||" ] && pass box-view-env || fail box-view-env "$r"
sw=$(basename "$(ls "$RUN"/sway-ipc.*.sock 2>/dev/null | head -1)")
r=$(podman exec osyr-box perl -MIO::Socket::UNIX -e 'for my $p (@ARGV) { my $s = IO::Socket::UNIX->new(Peer => $p);
    print(($s ? "REACHED:" : (-e $p ? "SEEN:" : "no:")) . "$p "); }' "$RUN/bus" "$RUN/systemd/private" "$RUN/$sw" "$RUN/osyr-chat.inbox" "$RUN/pipewire-0" 2>&1)
case "$r" in *REACHED*|*SEEN*|"") fail box-view-session-sockets-unreachable "$r" ;; *) pass box-view-session-sockets-unreachable ;; esac
# the tools themselves, when the box has them (Debian's base has neither busctl nor systemd-run: not installed for this)
r=$(osyr box run sh -c 'if command -v busctl >/dev/null; then busctl --user list >/dev/null 2>&1 && echo WORKED || echo failed; else echo absent; fi
    if command -v systemd-run >/dev/null; then systemd-run --user true >/dev/null 2>&1 && echo WORKED || echo failed; else echo absent; fi' --json | wj 'd["data"]["stdout"].split()')
case "$r" in *WORKED*) fail box-view-user-manager-tools "$r" ;; *) pass box-view-user-manager-tools ;; esac
# Wayland: the box's socket answers, and sway offers it none of the privileged protocols (virtual keyboard, screen
# copy, clipboard without focus, every window, layer shell) while the session's own socket still has them
r=$(PYTHONPATH=/usr/lib/osyr python3 -c 'import os; from osyr import wlsec
run = "'"$RUN"'"; box = wlsec.globals_of(os.path.join(run, "osyr-box", "wayland-0"))
full = wlsec.globals_of(os.path.join(run, os.environ.get("WAYLAND_DISPLAY") or "wayland-1"))
bad = {"zwp_virtual_keyboard_manager_v1", "zwlr_virtual_pointer_manager_v1", "zwlr_screencopy_manager_v1",
       "zwlr_data_control_manager_v1", "ext_data_control_manager_v1", "zwlr_foreign_toplevel_manager_v1", "zwlr_layer_shell_v1"}
print("ok" if "xdg_wm_base" in box and not bad & box and bad <= full else f"box={sorted(bad & box)} full={sorted(bad - full)}")' 2>&1)
[ "$r" = ok ] && pass box-view-wayland-sandboxed || fail box-view-wayland-sandboxed "$r"
# Sound: the box's pulse/native is its own server's socket (osyr-box-pulse.service, hard link), never the session's;
# it answers, sound out plays through it, and it loads no module a client asks for (the session's server does:
# module-ladspa-sink there loads a library by its path, outside the box). Since v0.71.0 the default is the server
# without capture (box.MICROPHONE = False): the box's programs play sound but cannot record.
P=unix:$RUN/osyr-box/pulse/native
ino() { stat -c %i "$1" 2>&1; }
[ "$(ino "$RUN/osyr-box/pulse/native")" = "$(ino "$RUN/osyr-box-pulse/native")" ] \
    && [ "$(ino "$RUN/osyr-box/pulse/native")" != "$(ino "$RUN/pulse/native")" ] \
    && PULSE_SERVER=$P timeout 10 pactl info >/dev/null 2>&1 && pass box-view-sound-link \
    || fail box-view-sound-link "$(ls -li "$RUN/osyr-box/pulse" "$RUN/osyr-box-pulse" "$RUN/pulse" 2>&1 | tr '\n' ' ') $(cat "$RUN/osyr/box-pulse.env" 2>&1)"
head -c 19200 /dev/zero | PULSE_SERVER=$P timeout 15 pacat --raw --format=s16le --rate=48000 --channels=1 \
    && pass box-view-sound-plays || fail box-view-sound-plays "pacat through the box's socket did not finish"
# ... and reaches the session's sound graph: while it plays, the session's own server sees one more playing stream
n0=$(timeout 10 pactl list short sink-inputs 2>/dev/null | wc -l)
head -c 576000 /dev/zero | PULSE_SERVER=$P timeout 15 pacat --raw --format=s16le --rate=48000 --channels=1 --client-name=osyr-box-probe &
ppid_=$!; sleep 2; n1=$(timeout 10 pactl list short sink-inputs 2>/dev/null | wc -l); wait "$ppid_" 2>/dev/null
[ "$n1" -gt "$n0" ] && pass box-view-sound-reaches-session || fail box-view-sound-reaches-session "sink-inputs before=$n0 during=$n1"
lm=$(PULSE_SERVER=$P timeout 10 pactl load-module module-null-sink sink_name=boxprobe 2>&1)
echo "$lm" | grep -qi denied && pass box-view-sound-no-modules || fail box-view-sound-no-modules "load-module='$lm'"
# The default: the microphone closed to the box. The server runs with the file without capture; through it no
# source but outputs' monitors
srcs=$(PULSE_SERVER=$P timeout 10 pactl list short sources 2>&1 | awk '{print $2}' | grep -v '\.monitor$' | tr '\n' ' ')
[ "$(ino "$RUN/osyr-box/pulse/native")" = "$(ino "$RUN/osyr-box-pulse/native")" ] && [ -z "$srcs" ] \
    && grep -qx 'OSYR_BOX_PULSE_CONF=osyr-box-pulse.conf' "$RUN/osyr/box-pulse.env" \
    && pass box-view-microphone-closed-default \
    || fail box-view-microphone-closed-default "sources='$srcs' $(cat "$RUN/osyr/box-pulse.env" 2>&1)"
echo "INFO box sources the session sees: $(timeout 10 pactl list short sources 2>&1 | awk '{print $2}' | tr '\n' ' ')"
# The switch open (box.MICROPHONE = True, not the default, no command sets it): the same server started again with
# the other file, whose clients have the ordinary access; sound out still plays. Put back to the default after.
(PYTHONPATH=/usr/lib/osyr python3 -c 'from osyr import box; box.MICROPHONE = True; print(box.view())' >/tmp/box-mic.out 2>&1)
lm=$(PULSE_SERVER=$P timeout 10 pactl load-module module-null-sink sink_name=boxprobe 2>&1)
[ "$(ino "$RUN/osyr-box/pulse/native")" = "$(ino "$RUN/osyr-box-pulse/native")" ] \
    && grep -qx 'OSYR_BOX_PULSE_CONF=osyr-box-pulse-mic.conf' "$RUN/osyr/box-pulse.env" \
    && PULSE_SERVER=$P timeout 10 pactl info >/dev/null 2>&1 \
    && echo "$lm" | grep -qi denied && head -c 19200 /dev/zero | PULSE_SERVER=$P timeout 15 pacat --raw --format=s16le --rate=48000 --channels=1 \
    && pass box-view-microphone-open-switch \
    || fail box-view-microphone-open-switch "$(cat /tmp/box-mic.out 2>&1) load-module='$lm' $(cat "$RUN/osyr/box-pulse.env" 2>&1)"
srcs=$(PULSE_SERVER=$P timeout 10 pactl list short sources 2>&1 | awk '{print $2}' | grep -v '\.monitor$' | tr '\n' ' ')
echo "INFO box sources with the microphone open: $srcs"
(PYTHONPATH=/usr/lib/osyr python3 -c 'from osyr import box; box.view()' >/dev/null 2>&1)
srcs=$(PULSE_SERVER=$P timeout 10 pactl list short sources 2>&1 | awk '{print $2}' | grep -v '\.monitor$' | tr '\n' ' ')
[ "$(ino "$RUN/osyr-box/pulse/native")" = "$(ino "$RUN/osyr-box-pulse/native")" ] && [ -z "$srcs" ] \
    && grep -qx 'OSYR_BOX_PULSE_CONF=osyr-box-pulse.conf' "$RUN/osyr/box-pulse.env" \
    && head -c 19200 /dev/zero | PULSE_SERVER=$P timeout 15 pacat --raw --format=s16le --rate=48000 --channels=1 \
    && pass box-view-microphone-closed-again \
    || fail box-view-microphone-closed-again "$(ls -li "$RUN/osyr-box/pulse" 2>&1 | tr '\n' ' ') sources='$srcs'"
r=$(osyr box status --json | wj 'd["data"]["microphone"]')
[ "$r" = closed ] && pass box-status-microphone-closed || fail box-status-microphone-closed "$r"
# One program given the microphone (osyr box microphone, osyr box term --microphone; box.mic_session): a sound server of
# its own, started for the run (here by hand, with the view the program's container gets), apart from the box's. The
# socket is linked only into osyr-box-mic; the box's view and server are untouched; stopping the unit removes it.
r=$(osyr box microphone --json </dev/null 2>&1 | wj 'd["code"]')
[ "$r" = USER_ONLY ] && pass box-microphone-command-needs-terminal || fail box-microphone-command-needs-terminal "$r"
r=$(osyr box status --json | wj 'd["data"]["microphone_programs"]')
[ "$r" = "[]" ] && pass box-microphone-nobody-by-default || fail box-microphone-nobody-by-default "$r"
(PYTHONPATH=/usr/lib/osyr python3 -c 'from osyr import box; box.camera_view(box.VIEW_MIC, mic=True)' >/tmp/box-micview.out 2>&1)
M="unix:$RUN/osyr-box-mic/pulse/native"
msrcs=$(PULSE_SERVER=$M timeout 10 pactl list short sources 2>&1 | awk '{print $2}' | grep -v '\.monitor$' | tr '\n' ' ')
lm=$(PULSE_SERVER=$M timeout 10 pactl load-module module-null-sink sink_name=micprobe 2>&1)
echo "INFO box microphone program's sources: $msrcs (a microphone on this computer: yes if any)"
[ "$(ino "$RUN/osyr-box-mic/pulse/native")" = "$(ino "$RUN/osyr-box-mic-pulse/native")" ] \
    && [ "$(ino "$RUN/osyr-box-mic/pulse/native")" != "$(ino "$RUN/osyr-box/pulse/native")" ] \
    && [ ! -e "$RUN/osyr-box/pulse/native-mic" ] && ! ls -R "$RUN/osyr-box" | grep -q mic \
    && echo "$lm" | grep -qi denied \
    && pass box-microphone-own-server || fail box-microphone-own-server "$(cat /tmp/box-micview.out) $(ls -liR "$RUN/osyr-box-mic" 2>&1 | tr '\n' ' ') load-module='$lm'"
bsrcs=$(PULSE_SERVER=$P timeout 10 pactl list short sources 2>&1 | awk '{print $2}' | grep -v '\.monitor$' | tr '\n' ' ')
[ -z "$bsrcs" ] && pass box-microphone-box-still-closed || fail box-microphone-box-still-closed "sources='$bsrcs'"
# nothing but microphones to record from: no virtual or duplex source (a real sound card's capture only)
vs=$(PULSE_SERVER=$M timeout 10 pactl list sources 2>&1 | grep -ci 'device.class = "filter"\|node.virtual = "true"')
[ "$vs" = 0 ] && pass box-microphone-only-microphones || fail box-microphone-only-microphones "virtual sources seen: $vs ($msrcs)"
systemctl --user stop osyr-box-mic-pulse.service
[ ! -S "$RUN/osyr-box-mic-pulse/native" ] && ! systemctl --user is-active --quiet osyr-box-mic-pulse.service \
    && pass box-microphone-server-stops || fail box-microphone-server-stops "$(ls -l "$RUN/osyr-box-mic-pulse" 2>&1 | tr '\n' ' ')"
# WirePlumber reads the image's settings only (its unit's drop-in)
r=$(systemctl --user show wireplumber.service -p Environment 2>&1)
case "$r" in *WIREPLUMBER_CONFIG_DIR=/etc/wireplumber:/usr/share/wireplumber*WIREPLUMBER_DATA_DIR=/usr/share/wireplumber*) pass box-wireplumber-pinned ;;
    *) fail box-wireplumber-pinned "$r" ;; esac
# One sandboxed Wayland listener per sway: the box's wayland-0 is a link to it, in OSYR's own folder
swpid=$(pgrep -u "$(id -u)" -x sway | head -1)
[ -S "$RUN/osyr/box-wayland.$swpid" ] && [ "$(ino "$RUN/osyr-box/wayland-0")" = "$(ino "$RUN/osyr/box-wayland.$swpid")" ] \
    && [ "$(ls "$RUN/osyr" | grep -c '^box-wayland\.')" = 1 ] && pass box-view-wayland-one-listener \
    || fail box-view-wayland-one-listener "$(ls -li "$RUN/osyr" "$RUN/osyr-box" 2>&1 | grep -i wayland | tr '\n' ' ')"
# What the session runs from the home is read-only in the box (docs/SECURITY.md "What the session runs from the home"):
# appending nothing, making a file in a folder, renaming: each refused. Git's settings in the box are its own.
# (Each probe in a subshell: Debian's sh is dash, and a failed redirection on ':' (a special built-in) ends a
# non-interactive dash at once, before any echo: the first refused write left an empty stdout, 22 Dec 2026.)
j=$(osyr box run sh -c 'for f in .bashrc .profile .bash_profile .inputrc .gitconfig; do ( : >> "$HOME/$f" ) 2>/dev/null && echo "WROTE:$f"; done
    for d in .config/sway .config/systemd .config/pipewire .config/wireplumber .config/gtk-3.0 .local/share/applications; do
        ( touch "$HOME/$d/osyr-probe" ) 2>/dev/null && echo "WROTE:$d"; done
    ( mv "$HOME/.bashrc" "$HOME/.bashrc.osyr-probe" ) 2>/dev/null && echo MOVED
    ( mv "$HOME/.config/sway" "$HOME/.config/sway.osyr-probe" ) 2>/dev/null && echo MOVED
    echo "git=$GIT_CONFIG_GLOBAL"' --json)
r=$(echo "$j" | wj '" ".join(d.get("data", {}).get("stdout", "").split())')
case "$r" in *WROTE*|*MOVED*) fail box-session-files-read-only "$r" ;;
    *"git=$HOME/.config/osyr-box/gitconfig"*) [ -f ~/.config/osyr-box/gitconfig ] && pass box-session-files-read-only || fail box-session-files-read-only "no gitconfig" ;;
    *) fail box-session-files-read-only "stdout='$r' result: $(echo "$j" | head -c 600)" ;; esac
rm -f ~/.config/sway/osyr-probe ~/.config/systemd/osyr-probe ~/.config/pipewire/osyr-probe ~/.config/wireplumber/osyr-probe \
    ~/.config/gtk-3.0/osyr-probe ~/.local/share/applications/osyr-probe
# podman's settings: every call of OSYR's with the image's (a ~/.config/containers is hidden from the box), and the
# box's network maps no address to the computer (pasta --map-guest-addr none): a service the computer offers on all
# its addresses does not answer the box at 169.254.1.2; names still resolve and the Internet answers
r=$(osyr box run sh -c 'ls -A "$HOME/.config/containers" | wc -l' --json | wj 'd["data"]["stdout"].strip()')
[ "$r" = 0 ] && pass box-podman-settings-hidden || fail box-podman-settings-hidden "$r"
python3 -c 'import socket, time; s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("0.0.0.0", 47123)); s.listen(4); time.sleep(40)' &
lpid=$!; sleep 1
r=$(podman exec osyr-box perl -MIO::Socket::INET -e 'my $s = IO::Socket::INET->new(PeerAddr => "169.254.1.2", PeerPort => 47123, Timeout => 5);
    print $s ? "REACHED " : "no "; print((gethostbyname("deb.debian.org"))[4] ? "dns " : "nodns ");
    my $w = IO::Socket::INET->new(PeerAddr => "deb.debian.org", PeerPort => 80, Timeout => 10); print $w ? "net" : "nonet";' 2>&1)
kill "$lpid" 2>/dev/null; wait "$lpid" 2>/dev/null
[ "$r" = "no dns net" ] && pass box-network-no-host-address || fail box-network-no-host-address "$r"
r=$(osyr box remove foot --json | wj 'd["ok"]'); [ "$r" = True ] && pass box-remove || fail box-remove "$r"
r=$(osyr box reset --json); t=$(echo "$r" | wj 'd["confirm"]')
[ "$(echo "$r" | jcode)" = CONFIRM_REQUIRED ] && [ "$(osyr box reset --confirm "$t" --json | wj 'd["ok"]')" = True ] && ! podman container exists osyr-box \
    && [ -f ~/box-visible.txt ] && pass box-reset || fail box-reset "$(echo "$r" | cut -c1-200)"
rm -f ~/.ssh/id_test ~/box-visible.txt ~/box-made.txt; podman rmi -a -f >/dev/null 2>&1
S tune2fs -m 5 "$rootdev" >/dev/null 2>&1
echo "INFO box-room at the end, with what was lent taken back: $(free) MB free"

# --- [piper] Neural voice (Piper): synthesizes a real sentence with each language's voice --------
for l in es en; do
    d=/usr/share/osyr/models/piper/$l
    rm -f /tmp/piper-$l.wav
    timeout 300 /opt/sherpa-onnx/bin/sherpa-onnx-offline-tts --vits-model=$d/model.onnx --vits-tokens=$d/tokens.txt \
        --vits-data-dir=/usr/share/osyr/models/piper/espeak-ng-data --sid="$(cat $d/sid)" --num-threads=2 \
        --output-filename=/tmp/piper-$l.wav "Hola, esto es una prueba de voz." > /tmp/piper-$l.out 2>&1
    s=$(python3 -c "import wave; w=wave.open('/tmp/piper-$l.wav'); print(round(w.getnframes() / w.getframerate(), 1))" 2>/dev/null)
    python3 -c "import sys; sys.exit(0 if 1.0 < float('${s:-0}') < 10 else 1)" && pass voice-piper-$l || \
        fail voice-piper-$l "${s:-no wav}: $(tail -2 /tmp/piper-$l.out | tr '\n' ' ')"
done

# --- [vision] On-demand vision: the first request to the guard's vision socket starts the server with the projector
if curl -sf -m 300 --unix-socket /run/osyr-llama-guard/vision.sock http://vision/health >/dev/null; then pass vision-on-demand
else fail vision-on-demand "$(systemctl status osyr-llama-vision --no-pager 2>&1 | tail -3 | tr '\n' ' ')"; fi
pgrep -af llama-server | grep -q -- '--mmproj' && pass vision-server-up || fail vision-server-up "$(pgrep -af llama-server | cut -c1-120)"
S systemctl stop osyr-llama-vision-proxy.service

# --- M4 begin ---
# The model guard (docs/MULTIUSER-PLAN.md 2.5): every program reaches the model through it; no other user reaches
# llama-server, reads the slots' prompt text or restores or saves another's prompt. The "other user" is a
# DynamicUser service (as the image's own services are), so these hold with one person or two.
G=/run/osyr-llama-guard/llama.sock
[ "$(systemctl is-active osyr-llama-guard.socket)" = active ] && pass guard-socket || \
    fail guard-socket "$(systemctl is-active osyr-llama-guard.socket)"
[ "$(stat -c %a "$G" 2>/dev/null)" = 666 ] && pass guard-socket-open || fail guard-socket-open "$(stat -c '%a %U' "$G" 2>&1)"
curl -sf -m 10 --unix-socket "$G" http://llama/health | grep -q '"ok"' && pass guard-health || \
    fail guard-health "$(curl -s -m 10 --unix-socket "$G" http://llama/health; journalctl -u osyr-llama-guard --no-pager -n 3 | tr '\n' ' ')"
m4args=$(tr '\0' ' ' < "/proc/$(systemctl show -p MainPID --value osyr-llama)/cmdline" 2>/dev/null)
echo "$m4args" | grep -q -- '--cache-ram 0' && pass llama-cache-ram-0 || fail llama-cache-ram-0 "$(echo "$m4args" | cut -c1-200)"
echo "$m4args" | grep -q -- '--host /run/osyr-llama/llama.sock' && ! echo "$m4args" | grep -q -- '--port' \
    && pass llama-unix-only || fail llama-unix-only "$(echo "$m4args" | cut -c1-200)"
python3 - <<'PY' && pass old-ports-closed || fail old-ports-closed "something listens on 8084-8086"
import sys
rows = [l.split() for f in ("/proc/net/tcp", "/proc/net/tcp6") for l in open(f).readlines()[1:]]
sys.exit(1 if any(r[3] == "0A" and int(r[1].rsplit(":", 1)[1], 16) in (8084, 8085, 8086) for r in rows) else 0)
PY
# The chat's kind gives the chat's slot, whatever the request says
slot=$(python3 -c 'import json, sys; sys.path.insert(0, "/usr/lib/osyr"); from osyr import llamaclient as c
r = c.urlopen(c.base() + "/completion", data=json.dumps({"prompt": "Hello", "n_predict": 2, "id_slot": 1}).encode(),
              timeout=300, kind="chat")
print(json.load(r).get("id_slot"))' 2>&1)
[ "$slot" = 0 ] && pass guard-chat-slot || fail guard-chat-slot "$slot"
curl -s -m 10 --unix-socket "$G" http://llama/slots | grep -q '"prompt"' && fail guard-slots-reduced "prompt text in /slots" \
    || pass guard-slots-reduced
curl -s -m 10 http://127.0.0.1:8083/slots | grep -q '"is_processing"' && ! curl -s -m 10 http://127.0.0.1:8083/slots | grep -q '"prompt"' \
    && pass guard-legacy-port || fail guard-legacy-port "$(curl -s -m 10 http://127.0.0.1:8083/slots | cut -c1-200)"
other() { S systemd-run --quiet --wait --pipe -p DynamicUser=yes -p ProtectHome=yes "$@" 2>&1; }
got=$(other /usr/bin/python3 -I -c 'import socket
s = socket.socket(socket.AF_UNIX)
try:
    s.connect("/run/osyr-llama/llama.sock"); print("reached")
except OSError as e:
    print(type(e).__name__)')
[ "$got" = PermissionError ] && pass llama-socket-guard-only || fail llama-socket-guard-only "$got"
got=$(other /usr/bin/curl -s -m 10 --unix-socket "$G" http://llama/slots)
echo "$got" | grep -q '"is_processing"' && ! echo "$got" | grep -q '"prompt"' && pass other-user-slots-no-text || \
    fail other-user-slots-no-text "$(echo "$got" | cut -c1-200)"
mine="prefix-u$(id -u)-0123456789abcdef.bin"
got=$(other /usr/bin/curl -s -o /dev/null -w '%{http_code}' -m 30 --unix-socket "$G" -H 'X-OSYR-Slot: chat' \
    -d "{\"filename\": \"$mine\"}" 'http://llama/slots/0?action=restore')
[ "$got" = 403 ] && pass other-user-restore-refused || fail other-user-restore-refused "HTTP $got"
got=$(other /bin/sh -c "curl -s -o /dev/null -w '%{http_code}' -m 30 --unix-socket $G -H 'X-OSYR-Slot: chat' \
    -d \"{\\\"filename\\\": \\\"prefix-u\$(id -u)-0123456789abcdef.bin\\\"}\" 'http://llama/slots/0?action=save'")
[ "$got" = 403 ] && pass other-user-save-refused || fail other-user-save-refused "HTTP $got"
journalctl -u osyr-llama-guard --no-pager | grep -q "now uid" && pass guard-hand-over-logged || \
    fail guard-hand-over-logged "$(journalctl -u osyr-llama-guard --no-pager -n 5 | tr '\n' ' ')"
journalctl -u osyr-llama-guard --no-pager | grep -q "Hello" && fail guard-log-no-content "prompt text in the journal" \
    || pass guard-log-no-content
people=$(python3 -c 'import sys; sys.path.insert(0, "/usr/lib/osyr"); from osyr import multiuser as m; print(len(m.people()))')
if [ "${people:-0}" -le 1 ]; then
    echo "$m4args" | grep -q -- '--slot-save-path' && pass slot-saving-one-person || fail slot-saving-one-person "$(echo "$m4args" | cut -c1-200)"
else
    got=$(curl -s -o /dev/null -w '%{http_code}' -m 30 --unix-socket "$G" -H 'X-OSYR-Slot: chat' \
        -d "{\"filename\": \"$mine\"}" 'http://llama/slots/0?action=save')
    [ "$got" = 403 ] && pass slot-saving-off-two-people || fail slot-saving-off-two-people "HTTP $got"
fi
# --- M4 end ---

# --- [models] A downloaded model: it lives in /home/.osyr/models and the service, which sees
# nothing else of /home, loads it from there. Last, because it reloads the model.
check ai-local-list osyr ai local list
# (a hard link where /home is on the system's partition, as in the USB image: the copy does
# not fit there)
S mkdir -p /home/.osyr/models
# the image's model, whatever its name (the fine-tuned one since v0.58.0)
SMALL_GGUF=$(ls /usr/share/osyr/models/*.gguf | grep -v mmproj | head -n1)
if S ln "$SMALL_GGUF" /home/.osyr/models/copy-of-4B.gguf 2>/dev/null || {
        [ "$(df -m /home | awk 'NR==2 {print $4}')" -gt 4000 ] &&
        S cp "$SMALL_GGUF" /home/.osyr/models/copy-of-4B.gguf; }; then
    S sed -i 's|^MODEL=.*|MODEL=/home/.osyr/models/copy-of-4B.gguf|' /etc/osyr/llama.conf
    wake_model   # (the model is on demand: held by the wake program, then restarted with the new file)
    S systemctl restart osyr-llama
    i=0; while [ $i -lt 120 ] && ! curl -sf -m 5 http://127.0.0.1:8083/health >/dev/null; do sleep 5; i=$((i + 1)); done
    m=$(osyr ai status --json | wj 'd["data"]["model"] if d["ok"] else d["code"]')
    seen=$(S ls -A "/proc/$(systemctl show -p MainPID --value osyr-llama)/root/home" 2>&1 | tr '\n' ' ')
    [ "$m" = copy-of-4B ] && pass model-from-home || \
        fail model-from-home "$m; $(journalctl -u osyr-llama --no-pager -n 4 | cut -c1-160 | tr '\n' ' ')"
    [ "$seen" = ".osyr " ] && pass model-service-home-hidden || fail model-service-home-hidden "$seen"
else
    fail model-from-home "less than 4 GB free in /home"
fi

# --- [skel] The shell files: shipped in /usr/share/osyr/skel, copied into the home as the user ---
# The image starts with them in place, owned by osyr, and the update step has recorded them
for f in .bashrc .bash_profile; do
    check "skel-$f-in-home" sh -c "cmp -s /usr/share/osyr/skel/$f ~/$f && [ \"\$(stat -c %U ~/$f)\" = $ME ]"
done
check "skel-none-in-overlay-home" sh -c '! ls $HOME/.bashrc.osyr-tmp $HOME/.bash_profile.osyr-tmp 2>/dev/null'
# A changed copy is kept and the shipped one is left beside it; an unchanged one follows the shipped one
# (both changed: the base, what was shipped last time, is made another one; with the shipped one unchanged since
# then, a changed copy is only kept and nothing is left beside it)
cp ~/.bashrc /tmp/bashrc.keep
mkdir -p ~/.local/state/osyr/skel-base
echo "# shipped before" > ~/.local/state/osyr/skel-base/.bashrc
echo "# mine" >> ~/.bashrc
/usr/lib/osyr/osyr-skel-sync >/dev/null 2>&1
grep -q '^# mine' ~/.bashrc && cmp -s ~/.bashrc.osyr-new /usr/share/osyr/skel/.bashrc && pass skel-changed-copy-kept || \
    fail skel-changed-copy-kept "$(ls -la ~/.bashrc* | tr '\n' ' ')"
rm -f ~/.bashrc.osyr-new; cp /tmp/bashrc.keep ~/.bashrc
cp /usr/share/osyr/skel/.bashrc ~/.local/state/osyr/skel-base/.bashrc
# Root's update never writes through a link planted in the user's folder. The updater's own function
# writes a file there, with the link waiting at the name the old updater used for its temporary file
# (<file>.osyr-tmp): the old code followed it and overwrote its target.
ln -sfn /etc/shadow ~/.skel-check.osyr-tmp
before=$(S sh -c 'stat -c "%U:%G %a" /etc/shadow; sha256sum /etc/shadow')
S env OSYR_UPDATE_ROOT=/ python3 -I -B -c '
import sys; sys.path.insert(0, "/usr/lib/osyr")
from osyr import update
update.write_file("home/osyr/.skel-check", b"x\n", "100644")'
after=$(S sh -c 'stat -c "%U:%G %a" /etc/shadow; sha256sum /etc/shadow')
[ "$before" = "$after" ] && [ -L ~/.skel-check.osyr-tmp ] && [ "$(cat ~/.skel-check 2>/dev/null)" = x ] && \
    pass skel-link-target-untouched || fail skel-link-target-untouched "$before / $after / $(ls -la ~/.skel-check* 2>&1 | tr '\n' ' ')"
rm -f ~/.skel-check ~/.skel-check.osyr-tmp
# The session start clears a link left under the old temporary name, never touching its target
ln -sfn /etc/shadow ~/.bashrc.osyr-tmp
/usr/lib/osyr/osyr-skel-sync >/dev/null 2>&1
[ ! -e ~/.bashrc.osyr-tmp ] && [ ! -L ~/.bashrc.osyr-tmp ] && [ "$(S stat -c %U /etc/shadow)" = root ] && \
    pass skel-old-link-cleared || fail skel-old-link-cleared "$(ls -la ~/.bashrc.osyr-tmp 2>&1) $(S stat -c %U /etc/shadow)"
# --- M1 begin ---
# --- M1 end ---

# --- [inputrc] A ~/.inputrc cannot change what the keys type in the chat ----------------------------
# GNU readline reads ~/.inputrc; a line that binds n to y would answer the chat's questions.
# osyr-chat sets INPUTRC to the image's own file before importing readline. Here the first
# lines of the installed chat (up to that import) run on a terminal in a home whose .inputrc
# maps n to y, and an n is typed at a question: it must arrive as n. The control without
# the INPUTRC line must give y, which also shows that this Python's readline reads the file.
[ -f /etc/osyr/inputrc ] && pass inputrc-file || fail inputrc-file "/etc/osyr/inputrc is missing"
mkdir -p /tmp/inputrc-test/home
printf '"n": "y"\n' > /tmp/inputrc-test/home/.inputrc
sed -n '1,/^import readline/p' /usr/bin/osyr-chat > /tmp/inputrc-test/real.py
grep -v INPUTRC /tmp/inputrc-test/real.py > /tmp/inputrc-test/control.py
for f in real control; do echo "print('GOT', repr(input('q> ')))" >> /tmp/inputrc-test/$f.py; done
cat > /tmp/inputrc-test/ask.py <<'PYEOF'
import os, pty, re, select, sys, time
env = dict(os.environ, HOME="/tmp/inputrc-test/home", TERM="xterm")
env.pop("INPUTRC", None)
pid, fd = pty.fork()
if pid == 0:
    os.execvpe("python3", ["python3", sys.argv[1]], env)
out, sent, end = b"", False, time.time() + 30
while time.time() < end:
    if select.select([fd], [], [], 0.2)[0]:
        try:
            d = os.read(fd, 4096)
        except OSError:
            break
        if not d:
            break
        out += d
    if not sent and b"q> " in out:
        time.sleep(0.2)
        os.write(fd, b"n\r")
        sent = True
os.waitpid(pid, 0)
m = re.search(rb"GOT '(.*?)'", out)
print(m.group(1).decode() if m else "no answer: " + out.decode(errors="replace")[-200:])
PYEOF
c=$(python3 /tmp/inputrc-test/ask.py /tmp/inputrc-test/control.py | tail -1)
r=$(python3 /tmp/inputrc-test/ask.py /tmp/inputrc-test/real.py | tail -1)
[ "$c" = y ] && pass inputrc-readline-reads-home || fail inputrc-readline-reads-home "the control answered '$c'"
[ "$r" = n ] && pass inputrc-chat-ignores-home || fail inputrc-chat-ignores-home "the chat's lines answered '$r'"
rm -rf /tmp/inputrc-test

# --- [edit-keys] Ctrl+Z and Ctrl+Y at the shell's and the chat's prompts, foot's and wmenu's keys (25 Dec 2026) ----
# foot refuses the names clipboard-copy-selected and drag-selects when it was built without OSYR's patches 0003, 0004
foot -C -c /etc/xdg/foot/foot.ini >/dev/null 2>&1 && pass edit-keys-foot-ini || \
    fail edit-keys-foot-ini "$(foot -C -c /etc/xdg/foot/foot.ini 2>&1 | grep -i err | head -2)"
grep -q OSYR_MENU_COPY_PICKS "$(command -v wmenu)" && pass edit-keys-wmenu || fail edit-keys-wmenu "wmenu without patch 0002"
cat > /tmp/edit-keys.py <<'PYEOF'
import os, pty, re, select, sys, time
CHAT = """import os, sys
os.environ['INPUTRC'] = '/etc/osyr/inputrc'
import readline
sys.path.insert(0, '/usr/lib/osyr')
from osyr import editkeys
editkeys.readline_keys()
with editkeys.no_suspend():
    print('GOT:' + input('ready> ') + ':')
"""
RC = "PS1='ready> '\n. /usr/share/osyr/edit-keys.bash\n"
def run(argv, *keys):
    pid, fd = pty.fork()
    if pid == 0:
        os.execvpe(argv[0], argv, dict(os.environ, TERM="foot"))
    out, keys, end, last = b"", list(keys), time.time() + 60, time.time()
    while time.time() < end:
        if select.select([fd], [], [], 0.2)[0]:
            try:
                out += os.read(fd, 4096)
            except OSError:
                break
            last = time.time()
        elif b"ready> " in out and time.time() - last > 0.6:
            if not keys:
                break
            os.write(fd, keys.pop(0))
            last = time.time()
    os.close(fd)
    os.waitpid(pid, 0)
    got = re.findall(rb"GOT:(.*?):", out)
    return got[-1].decode() if got else repr(out[-200:])
open("/tmp/edit-keys.rc", "w").write(RC)
SH = ["bash", "--noprofile", "--rcfile", "/tmp/edit-keys.rc", "-i"]
print(run(SH, b"printf 'GOT:%s:\\n' one two", b"\x17", b"\x17", b"\x1a", b"\x19", b"\x1a", b"\x1a", b"\r"))
print(run(["python3", "-c", CHAT], b"one two", b"\x17", b"\x1a", b"\x19", b"\r"))
print(run(SH, b"sleep 30\r", b"\x1a", b"echo GOT:$(jobs | grep -c Stopped):\r"))
PYEOF
python3 /tmp/edit-keys.py > /tmp/edit-keys.out 2>&1
# every interactive shell reads /etc/bash.bashrc (bash's patch), also with a home that has no ~/.bashrc
r=$(mkdir -p /tmp/ek-home; HOME=/tmp/ek-home script -qec "bash -ic 'echo KEYS:\$__osyr_keys; bind -v | grep bracketed'" /dev/null 2>&1 </dev/null)
echo "$r" | grep -q 'KEYS:1' && echo "$r" | grep -q 'enable-bracketed-paste on' && pass edit-keys-every-shell || \
    fail edit-keys-every-shell "$(echo "$r" | tail -2 | tr -d '\r' | tr '\n' ' ')"
rm -rf /tmp/ek-home
[ "$(sed -n 1p /tmp/edit-keys.out)" = two ] && pass edit-keys-shell || fail edit-keys-shell "$(sed -n 1p /tmp/edit-keys.out)"
[ "$(sed -n 2p /tmp/edit-keys.out)" = "one " ] && pass edit-keys-chat || fail edit-keys-chat "$(sed -n 2p /tmp/edit-keys.out)"
[ "$(sed -n 3p /tmp/edit-keys.out)" = 1 ] && pass edit-keys-suspend || fail edit-keys-suspend "$(sed -n 3p /tmp/edit-keys.out)"
rm -f /tmp/edit-keys.py /tmp/edit-keys.rc /tmp/edit-keys.out

# --- [diag-report] The problem report: a closed list of files, shown and asked before it is sent ----------
# The receiver is a closed local port (OSYR_DIAG_CONF), so nothing can leave the machine, even if
# the program is wrong. shell.log (every command the assistant ran) must never be in the bundle.
SL=$HOME/.local/state/osyr
mkdir -p "$SL" /tmp/diag-report
echo "vmcheck-canary-shell" > "$SL/shell.log"; echo "vmcheck-canary-other" > "$SL/vmcheck-new.log"
echo '{"event":"vmcheck"}' > "$SL/chat.log"
echo "0123456789abcdef0123456789abcdef" > /tmp/diag-report/token
printf 'URL="http://127.0.0.1:9/osyr-diag/upload"\nTOKEN_FILE=/tmp/diag-report/token\n' > /tmp/diag-report/diag.conf
export OSYR_DIAG_CONF=/tmp/diag-report/diag.conf
osyr-diag --local --quick --no-screenshots --no-chats > /tmp/diag-report/local.out 2>&1 </dev/null
tl=$(sed -n 's/.*saved \(\/tmp\/[^ ]*\.tar\.gz\).*/\1/p' /tmp/diag-report/local.out)
ll=$(gzip -dc "$tl" 2>/dev/null | tar -tf -)
echo "$ll" | grep -q '/chat\.log$' && ! echo "$ll" | grep -q 'shell\.log\|vmcheck-new' && \
    ! gzip -dc "$tl" | tar -xOf - 2>/dev/null | grep -q 'vmcheck-canary' && pass diag-closed-list || \
    fail diag-closed-list "$(echo "$ll" | grep 'log$' | tr '\n' ' ')"
[ "$(stat -c %a "$tl")" = 600 ] && pass diag-bundle-private || fail diag-bundle-private "$(stat -c %a "$tl")"
rm -f "$tl"
# No terminal and no --yes: it shows the list and does not upload; nothing is left in /tmp
ls /tmp/osyr-diag-*.tar.gz > /tmp/diag-report/before 2>/dev/null
osyr-diag --quick --no-screenshots --no-chats > /tmp/diag-report/ask.out 2>&1 </dev/null; rc=$?
ls /tmp/osyr-diag-*.tar.gz > /tmp/diag-report/after 2>/dev/null
[ $rc -ne 0 ] && grep -q 'chat\.log' /tmp/diag-report/ask.out && grep -q -- '--yes' /tmp/diag-report/ask.out && \
    ! grep -q 'uploading' /tmp/diag-report/ask.out && cmp -s /tmp/diag-report/before /tmp/diag-report/after && \
    pass diag-asks-before-upload || fail diag-asks-before-upload "rc=$rc $(tail -3 /tmp/diag-report/ask.out | tr '\n' ' ')"
# --yes goes on to the upload (it fails here: the port is closed) and keeps the bundle to copy by hand
osyr-diag --yes --quick --no-screenshots --no-chats > /tmp/diag-report/yes.out 2>&1 </dev/null; rc=$?
ty=$(sed -n 's/.*copy \(\/tmp\/[^ ]*\.tar\.gz\) by hand.*/\1/p' /tmp/diag-report/yes.out)
[ $rc -ne 0 ] && grep -q 'upload failed' /tmp/diag-report/yes.out && [ -s "$ty" ] && pass diag-yes-uploads || \
    fail diag-yes-uploads "rc=$rc $(tail -3 /tmp/diag-report/yes.out | tr '\n' ' ')"
rm -f "$ty" "$SL/shell.log" "$SL/vmcheck-new.log"; unset OSYR_DIAG_CONF
rm -rf /tmp/diag-report

# --- [sudo-ticket] What sudo remembers and who can use it: the chat's own functions in a new terminal ------
# (4 Dec 2026) A command that is not an administrator command has no terminal and no session in common
# with the chat, so it cannot use the password sudo remembers; how long that password is remembered for
# the administrator commands is /etc/osyr/security.conf (osyr sys sudo). Each case below is a fresh
# terminal, where sudo remembers nothing; "the person" is sudo -n typed in that same terminal.
cat > /tmp/sudo-drive.py <<'PYEOF'
import json, os, pty, re, select, subprocess, sys, time
CHILD = r"""
import importlib.machinery, importlib.util, json, os, subprocess, sys, types
sys.path.insert(0, "/usr/lib/osyr")
l = importlib.machinery.SourceFileLoader("osyr_chat", "/usr/bin/osyr-chat")
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", l)); l.exec_module(m)
sess = types.SimpleNamespace(cwd=os.path.expanduser("~"), provider={"local": True, "name": "local"})
for step in json.loads(sys.argv[1]):
    if step == "@turn-end":
        m.security.turn_ended()
    elif step == "@person":     # the person's own terminal, in the chat's window
        print("PERSON %d" % subprocess.run(["/usr/bin/sudo", "-n", "true"], capture_output=True).returncode, flush=True)
    else:
        name, command = ("osyr", step[5:]) if step.startswith("osyr ") else ("shell", step)
        print("RESULT " + m.run_tool({"id": "", "name": name, "arguments": json.dumps({"command": command})}, sess), flush=True)
print("DONE", flush=True)
"""
def drive(steps, answers, timeout=240):
    """steps: see CHILD; answers: what to type, in order, when a question ("ask") or the password ("pw") shows."""
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp("python3", ["python3", "-B", "-c", CHILD, json.dumps(steps)])
    buf, seen, answers, end = b"", 0, list(answers), time.time() + timeout
    pats = {"ask": rb"\[y/(a/)?N\] $", "pw": rb"[Pp]assword[^\n]*: ?$"}
    while time.time() < end and not re.search(rb"DONE\r?\n", buf):
        if not select.select([fd], [], [], 1)[0]:
            continue
        try:
            d = os.read(fd, 4096)
        except OSError:
            break
        if not d:
            break
        buf += d
        if answers and re.search(pats[answers[0][0]], buf[seen:]):
            time.sleep(0.5)
            os.write(fd, answers.pop(0)[1].encode() + b"\n")
            seen = len(buf)
    time.sleep(0.5)
    try:
        os.kill(pid, 9)
    except OSError:
        pass
    os.waitpid(pid, 0)
    text = buf.decode(errors="replace")
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("RESULT "):
            try:
                out.append(json.loads(line[7:]))
            except ValueError:
                out.append({"code": "BAD_RESULT"})
        elif line.startswith("PERSON "):
            out.append(int(line[7:]))
    return out, text, list(answers)
def setting(value):
    subprocess.run(["sudo", "-S", "-p", "", "sh", "-c", f"printf 'SUDO_PASSWORD={value}\\n' > /etc/osyr/security.conf"],
                   input=pw + "\n", text=True)
def show(name, ok, out, text):
    print(("PASS " + name) if ok else f"FAIL {name}: {json.dumps(out)[:240]} | {' '.join(text.split())[-200:]}")
pw = sys.argv[1]
Y, P = ("ask", "y"), ("pw", pw)
probe = "sh /tmp/probe-sudo.sh"
# minutes (as shipped). Since v0.65.0 a shell line run as administrator always ends with sudo forgetting the password,
# whatever the setting (the setting still governs the chat's own administrator commands: tests/security_cases.py):
# the window has no password after it, a plain command cannot use one, and the next administrator line asks again
setting("minutes")
out, text, left = drive(["sudo true", "@person", probe, "@person", "sudo true"], [Y, P, Y, Y, P])
show("sudo-minutes", len(out) == 5 and out[0].get("ok") and out[1] != 0 and out[3] != 0 and out[4].get("ok")
     and not left, out, text)
show("sudo-plain-command-cannot-use-it", len(out) == 5 and "SUDO-REFUSED" in out[2]["data"]["stdout"]
     and "TTY-CLOSED" in out[2]["data"]["stdout"], out, text)
# always: forgotten at once; the next administrator command asks again
setting("always")
out, text, left = drive(["sudo true", "@person", "sudo true", "@person"], [Y, P, Y, P])
show("sudo-always", len(out) == 4 and out[0].get("ok") and out[1] != 0 and out[2].get("ok") and out[3] != 0 and not left, out, text)
# task: the same for shell lines (forgotten after each one, so each asks), and nothing is left when the turn ends
setting("task")
out, text, left = drive(["sudo true", "@person", "sudo true", "@turn-end", "@person", "sudo true"], [Y, P, Y, P, Y, P])
show("sudo-task", len(out) == 5 and out[0].get("ok") and out[1] != 0 and out[2].get("ok") and out[3] != 0
     and out[4].get("ok") and not left, out, text)
# Changing the setting from the chat: a yes/no question (never "always"), then the password again, a moment after one
setting("minutes")
out, text, left = drive(["sudo true", "osyr sys sudo task"], [Y, P, Y, P])
show("sudo-setting-asks-password-again", len(out) == 2 and out[1].get("ok") and not left
     and "SUDO_PASSWORD=task" in open("/etc/osyr/security.conf").read(), out, text)
show("sudo-setting-no-always", bool(re.search(r"Run 'osyr sys sudo task'\? \[y/N\]", text)), out, text)
# A wrong password three times: nothing is changed
out, text, left = drive(["osyr sys sudo always"], [Y] + [("pw", "wrong-" + pw)] * 3)
show("sudo-setting-wrong-password", len(out) == 1 and out[0].get("code") == "SUDO_FAILED"
     and "SUDO_PASSWORD=task" in open("/etc/osyr/security.conf").read(), out, text)
# Answering "always" to the question is a no
out, text, left = drive(["osyr sys sudo always"], [("ask", "a")])
show("sudo-setting-always-is-no", len(out) == 1 and out[0].get("code") == "USER_DECLINED"
     and "SUDO_PASSWORD=task" in open("/etc/osyr/security.conf").read(), out, text)
# Reading it asks nothing
out, text, left = drive(["osyr sys sudo"], [])
show("sudo-setting-read", len(out) == 1 and out[0].get("ok") and out[0]["data"].get("sudo_password") == "task"
     and "[y/" not in text, out, text)
setting("minutes")
PYEOF
cat > /tmp/probe-sudo.sh <<'EOF'
#!/bin/sh
sudo -n true 2>/dev/null && echo SUDO-WORKED || echo SUDO-REFUSED
( : < /dev/tty ) 2>/dev/null && echo TTY-OPEN || echo TTY-CLOSED
EOF
python3 -B /tmp/sudo-drive.py "$PW" 2>&1 | grep -E '^(PASS|FAIL) ' > /tmp/sudo-drive.out
[ "$(wc -l < /tmp/sudo-drive.out)" = 9 ] && cat /tmp/sudo-drive.out || \
    fail sudo-ticket-in-terminal "$(python3 -B /tmp/sudo-drive.py "$PW" 2>&1 | tail -3 | tr '\n' ' ')"
S sh -c "printf 'SUDO_PASSWORD=minutes\n' > /etc/osyr/security.conf"
[ "$(stat -c '%a %U:%G' /etc/osyr/security.conf)" = "644 root:root" ] && ! (echo x >> /etc/osyr/security.conf) 2>/dev/null \
    && pass sudo-setting-file-root || fail sudo-setting-file-root "$(stat -c '%a %U:%G' /etc/osyr/security.conf)"
# Typed by the person in their own terminal: unaffected by any of this
sudo -k; echo "$PW" | sudo -S -p "" true 2>/dev/null && sudo -n true && pass sudo-own-terminal || fail sudo-own-terminal "sudo -n after typing the password"
sudo -k

# --- [sudo-path] sudo's own settings, and nothing planted in PATH runs as root (0.15) -------------------------
# sudo -V lists the PATH it puts in place of the caller's: it must be there whatever the package ships
sv=$(S sudo -V 2>&1)
echo "$sv" | grep -q "^Value to override user's \$PATH with: /usr/sbin:/usr/bin:/sbin:/bin$" && pass sudo-secure-path || \
    fail sudo-secure-path "$(echo "$sv" | grep -i 'path' | head -3 | tr '\n' ' ')"
sl=$(S sudo -l 2>&1)
miss=""; for d in env_reset use_pty timestamp_type=tty 'timestamp_timeout=5'; do echo "$sl" | grep -q "$d" || miss="$miss $d"; done
[ -z "$miss" ] && pass sudo-defaults || fail sudo-defaults "missing:$miss"
[ "$(stat -c '%a %U:%G' /etc/sudoers.d/00-osyr-defaults)" = "440 root:root" ] && S visudo -c >/dev/null 2>&1 && pass sudoers-valid || \
    fail sudoers-valid "$(stat -c '%a %U:%G' /etc/sudoers.d/00-osyr-defaults) $(S visudo -c 2>&1 | tail -2 | tr '\n' ' ')"
sp=$(echo "$PW" | PATH=/tmp/x:$PATH sudo -S -p "" sh -c 'echo $PATH')
[ "$sp" = /usr/sbin:/usr/bin:/sbin:/bin ] && pass sudo-path-replaced || fail sudo-path-replaced "the command got PATH=$sp"
sudo -k
# Planted programs at the front of PATH; each of the three passwordless rules is used once
rm -rf /tmp/plant; mkdir /tmp/plant
for p in python3 findmnt umount sync lsblk blkid mount systemctl; do
    printf '#!/bin/sh\necho %s >> /tmp/plant/ran\n' "$p" > /tmp/plant/$p; chmod 755 /tmp/plant/$p
done
PATH=/tmp/plant:$PATH sh -c 'findmnt; python3 --version' >/dev/null 2>&1
[ -e /tmp/plant/ran ] && pass plant-control || fail plant-control "a planted program did not run even without sudo"
rm -f /tmp/plant/ran
PATH=/tmp/plant:$PATH crontab -l >/dev/null 2>&1
PATH=/tmp/plant:$PATH sudo -n /usr/lib/osyr/osyr-crontab -l >/dev/null 2>&1
PATH=/tmp/plant:$PATH sudo -n /usr/lib/osyr/osyr-automount eject nothing-here >/dev/null 2>&1; r=$?
# (the third rule is only listed, not run: running it would suspend this machine)
PATH=/tmp/plant:$PATH sudo -n -l /usr/bin/systemctl suspend >/dev/null 2>&1; l=$?
[ ! -e /tmp/plant/ran ] && [ "$r" = 1 ] && [ "$l" = 0 ] && pass plant-not-run || \
    fail plant-not-run "ran: $(cat /tmp/plant/ran 2>/dev/null | tr '\n' ' ') eject=$r suspend-rule=$l"
rm -rf /tmp/plant
# The crontab rule belongs to osyr alone
rules=$(S cat /etc/sudoers.d/zz-osyr-* 2>/dev/null)   # (only root reads them)
sudo -n -l 2>/dev/null | grep -q 'NOPASSWD: /usr/lib/osyr/osyr-crontab' && echo "$rules" | grep -q NOPASSWD && ! echo "$rules" | grep -q '^ALL ' && \
    pass cron-rule-osyr-only || fail cron-rule-osyr-only "$(echo "$rules" | grep NOPASSWD | tr '\n' ' ')"

# --- [python-isolated] Python started by root loads nothing from the folder it is started in (0.3) ------------
badshebang=""
for f in /usr/bin/osyr /usr/bin/osyr-chat /usr/bin/osyr-firstboot /usr/bin/osyr-gpu-probe /usr/bin/osyr-help /usr/bin/osyr-hwtest \
         /usr/bin/osyr-install /usr/bin/osyr-status /usr/bin/osyr-voice /usr/lib/osyr/osyr-automount /usr/lib/osyr/osyr-diskwatch \
         /usr/lib/osyr/osyr-settings-root /usr/lib/osyr/osyr-lockimage; do
    [ "$(head -1 $f)" = '#!/usr/bin/python3 -I' ] || badshebang="$badshebang $f"
done
[ -z "$badshebang" ] && pass python-shebangs || fail python-shebangs "not '#!/usr/bin/python3 -I':$badshebang"
rm -rf /tmp/plant2; mkdir /tmp/plant2
for m in json subprocess; do printf "open('/tmp/plant2/ran', 'a').write('x')\n" > /tmp/plant2/$m.py; done
(cd /tmp/plant2 && python3 -c 'import json' >/dev/null 2>&1)
[ -e /tmp/plant2/ran ] && pass plant2-control || fail plant2-control "the planted json.py did not run without -I"
rm -f /tmp/plant2/ran
cd /tmp/plant2
S osyr sys power >/dev/null 2>&1
S osyr ai status >/dev/null 2>&1
S osyr update code check >/dev/null 2>&1
S osyr update image check >/dev/null 2>&1
S osyr-install --help >/dev/null 2>&1
S osyr-hwtest --help >/dev/null 2>&1
S osyr-help --plain >/dev/null 2>&1
S /usr/lib/osyr/osyr-automount >/dev/null 2>&1
S /usr/lib/osyr/osyr-automount eject nothing-here >/dev/null 2>&1
S /usr/lib/osyr/osyr-settings-root nothing >/dev/null 2>&1
S osyr-voice >/dev/null 2>&1
cd /
[ ! -e /tmp/plant2/ran ] && pass python-root-isolated || fail python-root-isolated "loaded from the current folder: $(cat /tmp/plant2/ran | tr '\n' ' ')"
rm -rf /tmp/plant2
sudo -k

# --- [print] Printing and scanning: CUPS only on its socket, Avahi announcing nothing, no saned (SECURITY 9a) ----
check print-tools sh -c 'command -v lp && command -v lpstat && command -v scanimage && test -x /usr/sbin/ipp-usb'
lpstat -e >/dev/null 2>&1   # (wakes CUPS from its socket)
sleep 2
ss -ltn 2>/dev/null | grep -q ':631\b' && fail cups-no-port "CUPS listens on TCP 631" || pass cups-no-port
[ -S /var/run/cups/cups.sock ] && pass cups-socket || fail cups-socket "no /var/run/cups/cups.sock"
r=$(osyr print list --json 2>/dev/null)
echo "$r" | grep -q '"code": "PRINT_NO_PRINTER"\|"code": "OK"' && pass print-list || fail print-list "$r"
# (no printer must be CUPS answering that it has none, not an error taken for it)
e=$(lpstat -e 2>&1 >/dev/null); rc=$?
{ [ $rc = 0 ] || echo "$e" | grep -qi 'no destinations'; } && pass cups-answers || fail cups-answers "exit $rc: $e"
# ipp-usb (when a USB printer has started it) serves on the loopback only
if systemctl is-active -q ipp-usb; then
    ss -ltnp 2>/dev/null | grep ipp-usb | grep -v ' 127\.0\.0\.1:\| \[::1\]:' | grep -q . \
        && fail ipp-usb-loopback "$(ss -ltnp | grep ipp-usb)" || pass ipp-usb-loopback
else
    echo "SKIP ipp-usb-loopback: no USB printer plugged in"
fi
grep -q '^ *interface *= *loopback' /etc/ipp-usb/ipp-usb.conf && pass ipp-usb-conf || fail ipp-usb-conf "not loopback"
# the person's programs cannot announce anything through Avahi, nor send mDNS themselves
if command -v avahi-publish >/dev/null; then
    timeout 5 avahi-publish -s osyr-test _http._tcp 8080 >/tmp/avahi-pub.$$ 2>&1
    grep -qi 'established\|registered' /tmp/avahi-pub.$$ && fail avahi-no-publish "$(cat /tmp/avahi-pub.$$)" \
        || pass avahi-no-publish
    rm -f /tmp/avahi-pub.$$
else
    python3 -c "
import subprocess, sys
p = subprocess.run(['busctl', 'call', 'org.freedesktop.Avahi', '/', 'org.freedesktop.Avahi.Server',
                    'EntryGroupNew'], capture_output=True, text=True, timeout=10)
sys.exit(0 if p.returncode != 0 else 1)" && pass avahi-no-publish || fail avahi-no-publish "EntryGroupNew allowed"
fi
S nft list chain inet osyr output 2>/dev/null | grep -Eq 'udp dport 5353 meta skuid != ("?avahi"?|[0-9]+) drop' \
    && pass mdns-only-avahi || fail mdns-only-avahi "no output rule for mDNS"
grep -q '^publish-addresses=no' /etc/avahi/avahi-daemon.conf && grep -q '^publish-workstation=no' /etc/avahi/avahi-daemon.conf \
    && pass avahi-quiet || fail avahi-quiet "avahi-daemon.conf announces"
systemctl is-active -q avahi-daemon && pass avahi-running || fail avahi-running "$(systemctl is-active avahi-daemon)"
systemctl is-enabled -q avahi-dnsconfd 2>/dev/null && fail avahi-dnsconfd "enabled" || pass avahi-dnsconfd
[ ! -e /usr/sbin/saned ] && [ ! -e /usr/sbin/cups-browsed ] && [ ! -e /usr/lib/cups/backend/snmp ] \
    && pass print-no-daemons || fail print-no-daemons "saned, cups-browsed or the snmp backend is in the image"
r=$(osyr scan list --json 2>/dev/null)
echo "$r" | grep -q '"code": "SCAN_NO_SCANNER"\|"code": "OK"' && pass scan-list || fail scan-list "$r"

# --- [hardening] The running system's settings: sysctl, kernel options, confined root services, ICMP, build, privileged programs (SECURITY-PLAN 4.2-4.8) ---
# 4.2: every value of etc/sysctl.d/80-osyr-hardening.conf, read back from /proc/sys
bad=""
for kv in kernel.kptr_restrict=1 kernel.dmesg_restrict=1 kernel.yama.ptrace_scope=1 kernel.unprivileged_bpf_disabled=1 \
        kernel.kexec_load_disabled=1 kernel.perf_event_paranoid=2 kernel.sysrq=0 fs.protected_hardlinks=1 \
        fs.protected_symlinks=1 fs.protected_fifos=2 fs.protected_regular=2 fs.suid_dumpable=0 \
        net.ipv4.conf.all.accept_redirects=0 net.ipv4.conf.default.accept_redirects=0 \
        net.ipv6.conf.all.accept_redirects=0 net.ipv6.conf.default.accept_redirects=0 \
        net.ipv4.conf.all.send_redirects=0 net.ipv4.conf.default.send_redirects=0 \
        net.ipv6.conf.all.use_tempaddr=2 net.ipv6.conf.default.use_tempaddr=2 "net.ipv4.ping_group_range=0 2147483647"; do
    k=${kv%%=*}; want=${kv#*=}; got=$(cat /proc/sys/$(echo "$k" | tr . /) 2>&1 | tr '\t' ' ')
    [ "$got" = "$want" ] || bad="$bad $k=$got(want $want)"
done
[ -z "$bad" ] && pass sysctl-hardening-values || fail sysctl-hardening-values "$bad"
# The interface that carries the default route (the real one, not "all"): systemd-networkd sets use_tempaddr per link
# (IPv6PrivacyExtensions=yes in its .network file, else it writes 0 over the sysctl), and the kernel reads the
# per-interface value for redirects. Both must be as the sysctl file says on every interface but lo.
dev=$(ip -o route show default 2>/dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -n 1)
if [ -n "$dev" ]; then
    got=$(cat /proc/sys/net/ipv6/conf/$dev/use_tempaddr 2>&1)
    [ "$got" = 2 ] && pass ipv6-tempaddr-on-real-interface || fail ipv6-tempaddr-on-real-interface "$dev use_tempaddr=$got (want 2)"
else
    fail ipv6-tempaddr-on-real-interface "no default route: no real interface to read"
fi
bad=""
for f in /proc/sys/net/ipv6/conf/*/accept_redirects /proc/sys/net/ipv4/conf/*/accept_redirects; do
    case "$f" in */lo/*) continue ;; esac
    [ "$(cat "$f" 2>&1)" = 0 ] || bad="$bad $f=$(cat "$f" 2>&1)"
done
[ -z "$bad" ] && pass redirects-off-on-every-interface || fail redirects-off-on-every-interface "$bad"
[ "$(systemctl is-failed systemd-sysctl.service)" != failed ] && pass sysctl-service-ok || \
    fail sysctl-service-ok "$(journalctl -b -u systemd-sysctl --no-pager -o cat 2>&1 | tail -3 | tr '\n' ' ')"
# user namespaces stay on: a rootless container and the boxes need them
python3 -c 'import os; os.unshare(os.CLONE_NEWUSER)' 2>/tmp/userns.err && pass userns-still-on || fail userns-still-on "$(cat /tmp/userns.err | tail -1)"
# ptrace_scope=1: a program cannot attach to another that is not its child (the child itself still can: gdb, strace)
python3 - <<'PY' && pass ptrace-not-a-stranger || fail ptrace-not-a-stranger "attached to a process that is not its child"
import ctypes, os, signal, subprocess, sys
libc = ctypes.CDLL(None, use_errno=True)
libc.ptrace.restype = ctypes.c_long
# a program that is not ours: started by a shell that exits at once, so init (or a reaper) adopts it
p = subprocess.run(["sh", "-c", "sleep 60 >/dev/null 2>&1 & echo $!"], capture_output=True, text=True)
pid = int(p.stdout.strip())
try:
    r = libc.ptrace(16, pid, None, None)        # PTRACE_ATTACH
    sys.exit(1 if r == 0 else 0)
finally:
    os.kill(pid, signal.SIGKILL)
PY
# 4.3: the kernel's own options, from /proc/config.gz (IKCONFIG_PROC)
if [ -r /proc/config.gz ]; then
    cfg=$(zcat /proc/config.gz)
    bad=""
    for o in X86_KERNEL_IBT BUG_ON_DATA_CORRUPTION LIST_HARDENED IOMMU_DEFAULT_DMA_STRICT DEBUG_FS_ALLOW_NONE; do
        echo "$cfg" | grep -q "^CONFIG_$o=y$" || bad="$bad $o"
    done
    for o in FIREWIRE FIREWIRE_OHCI FIREWIRE_SBP2 FIREWIRE_NET FIREWIRE_NOSY PROC_KCORE LEGACY_TIOCSTI \
            DEBUG_FS_ALLOW_ALL IOMMU_DEFAULT_DMA_LAZY; do
        echo "$cfg" | grep -q "^CONFIG_$o=[ym]$" && bad="$bad $o(on)"
    done
    [ -z "$bad" ] && pass kernel-hardening-options || fail kernel-hardening-options "$bad"
else
    fail kernel-hardening-options "no /proc/config.gz"
fi
[ ! -e /proc/kcore ] && pass no-proc-kcore || fail no-proc-kcore "/proc/kcore exists"
[ ! -e /sys/kernel/debug ] && ! grep -q '^debugfs ' /proc/mounts && pass no-debugfs || fail no-debugfs "debugfs is there"
[ "$(systemctl is-failed sys-kernel-debug.mount)" != failed ] && pass debugfs-mount-not-failed || fail debugfs-mount-not-failed "failed"
[ ! -d /sys/bus/firewire ] && pass no-firewire || fail no-firewire "/sys/bus/firewire exists"
# suspend still there (the lid and the idle lock use it)
grep -qw mem /sys/power/state && pass suspend-still-there || fail suspend-still-there "$(cat /sys/power/state)"
# 4.4: the confinement the units were given is what systemd applies, and none of them failed
bad=""
for u in osyr-diskwatch osyr-factory-check osyr-power osyr-version-sync osyr-zram osyr-firewall osyr-growroot; do
    [ "$(systemctl show -p NoNewPrivileges --value $u.service)" = yes ] || bad="$bad $u:NoNewPrivileges"
    [ "$(systemctl is-failed $u.service)" != failed ] || bad="$bad $u:failed"
done
for u in osyr-diskwatch osyr-factory-check osyr-power; do
    [ "$(systemctl show -p ProtectSystem --value $u.service)" = strict ] || bad="$bad $u:ProtectSystem"
done
[ "$(systemctl show -p IPAddressDeny --value osyr-zram.service)" != "" ] || bad="$bad osyr-zram:IPAddressDeny"
[ -z "$bad" ] && pass root-units-confined || fail root-units-confined "$bad"
# and still do their work: the zram swap is on, the firewall is loaded, the factory flag was written, diskwatch runs
[ "$(systemctl is-active osyr-zram.service)" = active ] && grep -q '^/dev/zram0 ' /proc/swaps && pass zram-works-confined || fail zram-works-confined "$(systemctl is-active osyr-zram.service); $(cat /proc/swaps | tr '\n' ' ')"
S nft list table inet osyr >/dev/null 2>&1 && [ "$(systemctl is-active osyr-firewall.service)" = active ] && pass firewall-loaded-confined || fail firewall-loaded-confined "$(systemctl is-active osyr-firewall.service)"
[ "$(systemctl is-active osyr-diskwatch.service)" = active ] && pass diskwatch-runs-confined || fail diskwatch-runs-confined "$(systemctl is-active osyr-diskwatch.service)"
[ -e /run/osyr/factory-checked ] && pass factory-check-wrote-flag || fail factory-check-wrote-flag "no /run/osyr/factory-checked: $(journalctl -b -u osyr-factory-check --no-pager -o cat 2>&1 | tail -3 | tr '\n' ' ')"
[ -s /run/osyr/power.json ] && pass power-wrote-state || fail power-wrote-state "no /run/osyr/power.json: $(journalctl -b -u osyr-power --no-pager -o cat 2>&1 | tail -3 | tr '\n' ' ')"
# the processor's power limit (v0.73.0): the VM has no powercap, so the unit must end well and say so (exit 0, unsupported)
S systemctl start osyr-power-limit.service >/dev/null 2>&1
[ "$(systemctl show -p Result --value osyr-power-limit.service)" = success ] && [ "$(systemctl show -p NoNewPrivileges --value osyr-power-limit.service)" = yes ] \
    && pass power-limit-unit-harmless || fail power-limit-unit-harmless "$(systemctl show -p Result --value osyr-power-limit.service): $(journalctl -b -u osyr-power-limit --no-pager -o cat 2>&1 | tail -3 | tr '\n' ' ')"
if [ ! -d /sys/class/powercap ] || ! ls /sys/class/powercap 2>/dev/null | grep -q '^intel-rapl'; then
    osyr sys power limit --json 2>&1 | grep -q POWER_LIMIT_UNSUPPORTED && pass power-limit-unsupported-in-vm || fail power-limit-unsupported-in-vm "$(osyr sys power limit --json 2>&1 | tail -1)"
fi
[ "$(systemctl show -p Result --value osyr-version-sync.service)" = success ] && pass version-sync-confined || fail version-sync-confined "$(systemctl show -p Result --value osyr-version-sync.service)"
# the disk mounted by osyr-automount must be seen by the session (no private mount namespace): a real removable disk
# is not at hand in the VM, so what is read here is the settings of an instance of the unit (loaded, not started)
[ "$(systemctl show -p NoNewPrivileges --value osyr-automount@vm-check.service)" = yes ] && [ "$(systemctl show -p ProtectSystem --value osyr-automount@vm-check.service)" = no ] \
    && [ "$(systemctl show -p PrivateTmp --value osyr-automount@vm-check.service)" = no ] && pass automount-no-mount-namespace || fail automount-no-mount-namespace "the automount unit got a mount-namespace directive"
# the model's units: no network but this computer's own
bad=""
for u in osyr-llama osyr-llama-vision osyr-embed osyr-llama-guard osyr-llama-vision-proxy osyr-embed-proxy; do
    systemctl show -p IPAddressDeny --value $u.service | grep -q . || bad="$bad $u"
done
[ -z "$bad" ] && pass model-units-no-network || fail model-units-no-network "no IPAddressDeny:$bad"
if systemctl is-active -q osyr-llama.service; then
    curl -sf -m 5 http://127.0.0.1:8083/health >/dev/null && pass model-answers-on-loopback || fail model-answers-on-loopback "no answer from 127.0.0.1:8083"
fi
# the unit's own score, when the image has the tool: shown, not asserted
command -v systemd-analyze >/dev/null && for u in osyr-diskwatch osyr-factory-check osyr-power osyr-version-sync osyr-zram \
        osyr-firewall osyr-growroot osyr-automount@ crond osyr-boot-ok; do
    echo "INFO exposure $u: $(systemd-analyze security --no-pager $u.service 2>/dev/null | tail -1)"
done
# 4.5: ICMP, only the named types; IPv6 neighbour discovery still works
rules=$(S nft list chain inet osyr input 2>&1)
echo "$rules" | grep -Eq 'l4proto (ipv6-)?icmp accept' && fail icmp-typed-only "an ICMP rule accepts every type" || pass icmp-typed-only
echo "$rules" | grep -q 'destination-unreachable' && echo "$rules" | grep -q 'packet-too-big' && echo "$rules" | grep -q 'nd-neighbor-advert' \
    && echo "$rules" | grep -q 'nd-router-advert' && echo "$rules" | grep -Eq 'echo-request limit rate 5/second' \
    && pass icmp-rules-loaded || fail icmp-rules-loaded "$(echo "$rules" | grep -i icmp | tr '\n' ' ')"
# The gateway and its interface by their keywords, not by column: systemd-networkd gives the route a nexthop object, so
# the line is 'default nhid 3392142995 via fe80::2 dev ens2 proto ra ...' (13 Dec 2026: the third word was the nhid).
# A link-local gateway needs its interface (fe80::2%ens2). tests/hardening_cases.py runs this awk on both forms.
GW6_AWK='{ v = ""; d = ""; for (i = 1; i < NF; i++) { if ($i == "via") v = $(i + 1); if ($i == "dev") d = $(i + 1) } if (v != "") { print v, d; exit } }'
gw6x=$(ip -6 route show default 2>/dev/null | awk "$GW6_AWK")
gw6=${gw6x%% *}; gw6dev=${gw6x#* }
if [ -n "$gw6" ]; then
    case $gw6 in fe80:*) gw6to="$gw6%$gw6dev" ;; *) gw6to=$gw6 ;; esac
    ping -6 -c 2 -W 5 "$gw6to" >/tmp/ping6gw.err 2>&1 && pass ipv6-gateway-answers || \
        fail ipv6-gateway-answers "no answer from $gw6to (neighbour discovery or its ICMP): $(tail -2 /tmp/ping6gw.err | tr '\n' ' ')"
    ip -6 neigh show dev "$gw6dev" 2>/dev/null | grep -E "^$gw6 .*(REACHABLE|STALE|DELAY|PROBE)" >/dev/null && pass ipv6-neighbour-learnt || \
        fail ipv6-neighbour-learnt "$(ip -6 neigh show | tr '\n' ' ')"
else
    echo "SKIP ipv6-gateway: this VM has no IPv6 default route"
fi
ping -c 2 -W 5 "$HOST" >/dev/null 2>&1 && pass ipv4-ping-out || echo "INFO ipv4 ping to $HOST gets no answer (the host may drop it)"
# iwd: the wifi address is the network's own, not the hardware address
grep -q '^AddressRandomization=network$' /etc/iwd/main.conf && pass iwd-address-randomization || fail iwd-address-randomization "$(grep -i random /etc/iwd/main.conf)"
# Bluetooth: AutoEnable=false was not applied (docs/HARDENING-PART-B-NOTES.md); said here so the log shows the state
echo "INFO bluetooth AutoEnable: $(grep -s '^AutoEnable' /etc/bluetooth/main.conf || echo 'default (true)')"
# 4.7: the image's own programs are position independent and have full RELRO
python3 - <<'PY' && pass build-pie-relro || fail build-pie-relro "$(cat /tmp/hardening-elf.txt 2>/dev/null | head -3 | tr '\n' ' ')"
import struct, sys
def elf(path):
    d = open(path, "rb").read(65536)
    if d[:4] != b"\x7fELF" or d[4] != 2:
        return "not a 64-bit ELF"
    etype = struct.unpack_from("<H", d, 16)[0]
    phoff, = struct.unpack_from("<Q", d, 32)
    phentsize, phnum = struct.unpack_from("<HH", d, 54)
    relro, dyn = False, None
    for i in range(phnum):
        p = phoff + i * phentsize
        ptype = struct.unpack_from("<I", d, p)[0]
        if ptype == 0x6474e552:
            relro = True
        elif ptype == 2:
            dyn = struct.unpack_from("<QQ", d, p + 8)   # p_offset, p_vaddr
            dsize = struct.unpack_from("<Q", d, p + 32)[0]
    now = False
    if dyn:
        raw = open(path, "rb").read()
        for q in range(dyn[0], dyn[0] + dsize, 16):
            tag, val = struct.unpack_from("<qQ", raw, q)
            if tag == 0: break
            if tag == 24 or (tag == 30 and val & 8) or (tag == 0x6ffffffb and val & 1):
                now = True
    out = []
    if etype != 3: out.append("not PIE")
    if not (relro and now): out.append("not full RELRO")
    return ", ".join(out)
bad = []
# (shadow's chpasswd, not /usr/bin/passwd: since v0.60 that is OSYR's Python wrapper, docs/MULTIUSER-PLAN.md 2.3.3)
for f in ("/usr/bin/sudo", "/usr/sbin/chpasswd", "/usr/sbin/unix_chkpwd", "/usr/bin/bwrap", "/usr/sbin/nft",
          "/usr/lib/systemd/systemd", "/usr/sbin/crond", "/bin/busybox", "/usr/bin/python3"):
    import os
    try:
        r = elf(os.path.realpath(f))
    except OSError as e:
        r = f"unreadable: {e}"
    if r: bad.append(f"{f}: {r}")
open("/tmp/hardening-elf.txt", "w").write("\n".join(bad))
sys.exit(1 if bad else 0)
PY
# no PAM service takes an empty password: /etc/pam.d, and /usr/lib/pam.d for the services /etc/pam.d does not have
nl=""
for f in /etc/pam.d/*; do grep -v '^[[:space:]]*#' "$f" | grep -q nullok && nl="$nl $f"; done
for f in /usr/lib/pam.d/*; do [ -e "/etc/pam.d/$(basename "$f")" ] || { grep -v '^[[:space:]]*#' "$f" | grep -q nullok && nl="$nl $f"; }; done
[ -z "$nl" ] && pass pam-no-nullok || fail pam-no-nullok "$nl"
# The person's home as osyr-getty finds it at each start, to close the home and OSYR's folders: the image has no getent,
# and with it nothing was found or closed on a real start (v0.59.0 on the laptop: two folders left 0755 from an older
# version)
h=$(/usr/lib/osyr/osyr-getty --home 2>&1)
[ "$h" = "$HOME" ] && pass getty-finds-the-home || fail getty-finds-the-home "got '$h'"
# 4.8: the privileged programs are the ones in the list, and nothing else
LIST=/usr/share/osyr/privileged-programs.txt
# (the image's find is BusyBox's, which has no -printf: the walk is Python's. /usr/sbin is a link to bin (merged /usr),
# so a listed path is compared by its real folder: /usr/sbin/unix_chkpwd is found as /usr/bin/unix_chkpwd)
want=$(sed 's/#.*//' $LIST | sed '/^\[capabilities\]/,$d' | awk 'NF' | while read -r m o p; do
    echo "$m $o $(readlink -f "$(dirname "$p")")/$(basename "$p")"; done | sort)
have=$(python3 - <<'PY' | sort
import grp, os, pwd, stat
dev = os.lstat("/").st_dev
def name(f, i):
    try:
        return f(i)[0]
    except KeyError:
        return str(i)
for d, dirs, files in os.walk("/"):
    keep = []
    for x in dirs:
        try:
            if os.lstat(os.path.join(d, x)).st_dev == dev:
                keep.append(x)
        except OSError:
            pass
    dirs[:] = keep
    for f in files:
        p = os.path.join(d, f)
        try:
            st = os.lstat(p)
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode) and st.st_mode & 0o6000:
            print(f"{stat.S_IMODE(st.st_mode):o} {name(pwd.getpwuid, st.st_uid)}:{name(grp.getgrgid, st.st_gid)} {p}")
PY
)
[ -n "$have" ] || have="(the walk found nothing)"
[ "$want" = "$have" ] && pass privileged-programs-listed || fail privileged-programs-listed "new: $(echo "$have" | grep -vxF "$want" | tr '\n' ';') gone: $(echo "$want" | grep -vxF "$have" | tr '\n' ';')"
python3 - <<'PY' && pass no-file-capabilities || fail no-file-capabilities "$(cat /tmp/hardening-caps.txt 2>/dev/null | head -3 | tr '\n' ' ')"
import os, sys
found = []
for top in ("/usr", "/bin", "/sbin", "/lib", "/opt", "/etc"):
    for d, _, files in os.walk(top):
        for f in files:
            p = os.path.join(d, f)
            try:
                if not os.path.islink(p) and "security.capability" in os.listxattr(p):
                    found.append(p)
            except (OSError, TypeError):
                pass
open("/tmp/hardening-caps.txt", "w").write("\n".join(found))
sys.exit(1 if found else 0)
PY
# the seven that lost the setuid bit (board/osyr/permissions.txt): still installed, mode 0755, root's (busybox and ping below)
bad=""
for f in /usr/bin/chfn /usr/bin/chsh /usr/bin/chage /usr/bin/expiry /usr/bin/gpasswd /usr/bin/newgrp /usr/libexec/ssh-keysign; do
    [ "$(stat -c '%a %U' $f 2>/dev/null)" = "755 root" ] || bad="$bad $f=$(stat -c '%a %U' $f 2>&1)"
done
[ -z "$bad" ] && pass setuid-taken-off-seven || fail setuid-taken-off-seven "$bad"
# BusyBox itself is not setuid, and ping is iputils' (a real file, not a link to busybox, no bit, no capability)
[ "$(stat -c '%a %U' /bin/busybox)" = "755 root" ] && pass busybox-not-setuid || fail busybox-not-setuid "$(stat -c '%a %U' /bin/busybox)"
pp=$(readlink -f /usr/bin/ping)
[ "$(basename "$pp")" = ping ] && [ "$(stat -c '%a %U' "$pp")" = "755 root" ] && ping -V 2>&1 | grep -q iputils \
    && pass ping-is-iputils || fail ping-is-iputils "$pp $(stat -c '%a' "$pp") $(ping -V 2>&1 | head -1)"
# ping as the person, with no privilege: ICMP datagram sockets, IPv4 and IPv6 (net.ipv4.ping_group_range)
[ "$(id -u)" != 0 ] && ping -c 1 -W 3 127.0.0.1 >/dev/null 2>/tmp/ping4.err && pass ping-as-person-ipv4 || fail ping-as-person-ipv4 "$(head -2 /tmp/ping4.err | tr '\n' ' ')"
ping -6 -c 1 -W 3 ::1 >/dev/null 2>/tmp/ping6.err && pass ping-as-person-ipv6 || fail ping-as-person-ipv6 "$(head -2 /tmp/ping6.err | tr '\n' ' ')"
# su is BusyBox's and needs the bit it no longer has: it refuses at once, with no prompt, for the person
timeout 10 su -c true </dev/null >/dev/null 2>/tmp/su.err; rc=$?
[ "$rc" != 0 ] && [ "$rc" != 124 ] && grep -qi 'suid\|permission\|must be' /tmp/su.err && pass su-refused-for-person || fail su-refused-for-person "rc=$rc $(head -2 /tmp/su.err | tr '\n' ' ')"
# passwd (v0.60) is OSYR's wrapper over osyr-homekey passwd, with no setuid bit: it changes only the caller's own
# password and refuses any argument (another person's is `osyr people password NAME`); the lock's unix_chkpwd is
# checked in the [desktop] section (lock-password-ok)
pw=$(/usr/bin/passwd -S 2>&1 </dev/null); rc=$?
[ "$rc" = 2 ] && echo "$pw" | grep -q 'only your own password' && [ "$(stat -c '%a %U' /usr/bin/passwd)" = "755 root" ] \
    && pass passwd-wrapper-own-only || fail passwd-wrapper-own-only "rc=$rc $(stat -c '%a %U' /usr/bin/passwd) $pw"
[ "$(stat -c '%a %U' /usr/bin/newuidmap /usr/bin/newgidmap /usr/bin/sudo /usr/sbin/unix_chkpwd | tr '\n' ';')" = "4755 root;4755 root;4755 root;4755 root;" ] \
    && pass setuid-kept-where-needed || fail setuid-kept-where-needed "$(stat -c '%n %a' /usr/bin/newuidmap /usr/bin/newgidmap /usr/bin/sudo /usr/sbin/unix_chkpwd | tr '\n' ';')"
[ ! -u /usr/bin/bwrap ] && pass bwrap-not-setuid || fail bwrap-not-setuid "bwrap is setuid"
# --- E begin ---
# --- [homekey] Per-person home encryption (package E, docs/MULTIUSER-PLAN.md 2.3): needs an installed disk (/home ext4
# -O encrypt, /home/.osyr-state). A person "hkt" is made here, logged in through the real PAM stack "login" (a small
# ctypes PAM client run as root, as greetd does), checked, logged out, and removed again.
# S gives sudo the password on stdin, so nothing piped or here-documented into S arrives: input goes through a file (Sf).
# The person cannot write in /run: the files this shell writes are in a folder of its own in /tmp.
# Rewritten for that on 25 Dec 2026; NOT RUN IN A VM since.
if ! S test -d /home/.osyr-state; then
    echo "INFO homekey: no state folder (the USB stick): skipped"
else
HK=/usr/lib/osyr/osyr-homekey; HP1='hkt first password 1'; HP2='hkt second password 2'
if grep -qw aes /proc/cpuinfo; then
    grep -q 'xts-aes-aesni' /proc/crypto && pass homekey-aesni || fail homekey-aesni "no xts-aes-aesni in /proc/crypto (kernel)"
else
    echo "INFO homekey-aesni: this CPU has no AES instructions (QEMU without KVM): not checked"
fi
Sf() { f=$1; shift; S sh -c 'f=$1; shift; exec "$@" < "$f"' sh "$f" "$@"; }     # Sf FILE COMMAND...: as root, FILE on stdin
hkt_d=$(mktemp -d /tmp/hkt-XXXXXX)
cat > "$hkt_d/pam.py" <<'PY'
import ctypes, os, sys, time
lib = ctypes.CDLL("libpam.so.0")
class Msg(ctypes.Structure): _fields_ = [("style", ctypes.c_int), ("msg", ctypes.c_char_p)]
class Resp(ctypes.Structure): _fields_ = [("resp", ctypes.c_void_p), ("code", ctypes.c_int)]
CONV = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.POINTER(Msg)),
                        ctypes.POINTER(ctypes.POINTER(Resp)), ctypes.c_void_p)
class Conv(ctypes.Structure): _fields_ = [("conv", CONV), ("data", ctypes.c_void_p)]
libc = ctypes.CDLL(None); libc.calloc.restype = ctypes.c_void_p; libc.strdup.restype = ctypes.c_void_p
pw = sys.stdin.readline().rstrip("\n").encode()
def conv(n, msgs, resp, data):
    arr = libc.calloc(n, ctypes.sizeof(Resp))
    for i in range(n):
        ctypes.cast(arr, ctypes.POINTER(Resp))[i].resp = libc.strdup(pw)
    resp[0] = ctypes.cast(arr, ctypes.POINTER(Resp)); return 0
c = Conv(CONV(conv), None); h = ctypes.c_void_p()
lib.pam_getenv.restype = ctypes.c_char_p
print("start", lib.pam_start(b"login", sys.argv[1].encode(), ctypes.byref(c), ctypes.byref(h)), flush=True)
for step in ("pam_authenticate", "pam_acct_mgmt", "pam_open_session"):
    rc = getattr(lib, step)(h, 0); print(step, rc, flush=True)
    if rc: lib.pam_end(h, rc); sys.exit(1)
print("locked", (lib.pam_getenv(h, b"OSYR_HOME_LOCKED") or b"").decode(), flush=True)
while not os.path.exists(sys.argv[2]): time.sleep(0.2)
print("close", lib.pam_close_session(h, 0), flush=True); lib.pam_end(h, 0)
PY
S install -m 600 "$hkt_d/pam.py" /run/hkt-pam.py
hkt_login() { # hkt_login PASSWORD OUTFILE STOPFILE: a session in the background, until STOPFILE exists
    rm -f "$3"; printf '%s\n' "$1" > "$2.pw"
    Sf "$2.pw" python3 /run/hkt-pam.py hkt "$3" > "$2" 2>&1 &
    i=0; while [ $i -lt 60 ] && ! grep -q '^locked\|_.* [1-9]' "$2" 2>/dev/null; do sleep 1; i=$((i+1)); done
}
hkt_logout() { S touch "$1"; sleep 2; S "$HK" sweep >/dev/null; }
hk_status() { S "$HK" status hkt | wj "d['people'][0]['$1']"; }
# Create (useradd -M is M1's; the helper makes the home, the key file and the phrase)
S userdel hkt >/dev/null 2>&1; S useradd -M -G osyr-people hkt
printf '%s\n' "$HP1" > "$hkt_d/create"
r=$(Sf "$hkt_d/create" sh -c "$HK create hkt 3>/run/hkt-phrase")
PH=$(S cat /run/hkt-phrase)
[ "$(echo "$r" | wj 'd["ok"]')" = True ] && [ -n "$PH" ] && pass homekey-create || fail homekey-create "$r"
[ "$(S stat -c %a:%U /home/hkt)" = 700:hkt ] && pass homekey-home-0700 || fail homekey-home-0700 "$(S stat -c %a:%U /home/hkt)"
[ "$(hk_status policy_ok)" = True ] && [ "$(hk_status key_loaded)" = False ] && pass homekey-made-locked || fail homekey-made-locked "$(S $HK status hkt)"
S ls -A /home/hkt | grep -qx '.bashrc' && fail homekey-names-hidden "root reads the names while logged out" || pass homekey-names-hidden
# Log in: the home opens; root and hkt read it while the session lasts
hkt_login "$HP1" "$hkt_d/s1" "$hkt_d/stop1"
grep -q '^pam_open_session 0' "$hkt_d/s1" && grep -qx 'locked ' "$hkt_d/s1" && pass homekey-login-opens || fail homekey-login-opens "$(tr '\n' ' ' < "$hkt_d/s1")"
S -u hkt cat /home/hkt/.bashrc >/dev/null 2>&1 && [ "$(hk_status key_loaded)" = True ] && pass homekey-readable || fail homekey-readable "$(S -u hkt ls -A /home/hkt 2>&1 | head -3)"
# Podman (the box's engine) with its storage on the encrypted home (plan 2.3.5, D9)
huid=$(id -u hkt)
S tar -C / -cf /run/hkt-bb.tar bin/busybox && S chmod 644 /run/hkt-bb.tar
pr=$(S -u hkt env XDG_RUNTIME_DIR=/run/user/$huid HOME=/home/hkt sh -c 'cd && podman import -q /run/hkt-bb.tar localhost/hkt-bb >/dev/null && podman run --rm localhost/hkt-bb /bin/busybox echo box-ok; podman info --format "{{.Store.GraphDriverName}} {{.Store.GraphRoot}}"' 2>&1)
echo "$pr" | grep -qx box-ok && echo "$pr" | grep -q ' /home/hkt/' && pass homekey-podman-on-fscrypt || fail homekey-podman-on-fscrypt "$(echo "$pr" | tail -3 | tr '\n' ' ' | cut -c1-300)"
echo "INFO homekey podman: $(echo "$pr" | tail -1)"
# A cron-like job of hkt left running is ended at logout; the key goes
S -u hkt sh -c 'cd /home/hkt && exec sleep 600' >/dev/null 2>&1 &
sleep 1
hkt_logout "$hkt_d/stop1"
[ "$(hk_status key_loaded)" = False ] && [ "$(hk_status busy)" = False ] && pass homekey-logout-locks || fail homekey-logout-locks "$(S $HK status hkt)"
[ -z "$(pgrep -u hkt)" ] && pass homekey-logout-kills || fail homekey-logout-kills "$(pgrep -u hkt -a | head -3 | tr '\n' ' ')"
S ls -A /home/hkt | grep -qx '.bashrc' && fail homekey-names-hidden-after "names readable after logout" || pass homekey-names-hidden-after
S -u hkt cat /home/hkt/.bashrc >/dev/null 2>&1 && fail homekey-sudo-u-enokey "read while locked" || pass homekey-sudo-u-enokey
# sudo's own stack never opens a home
grep -q pam_osyr_home /etc/pam.d/sudo && fail homekey-not-in-sudo "pam.d/sudo lists the module" || pass homekey-not-in-sudo
# A wrong password does not open it
hkt_login 'not the password at all' "$hkt_d/s2" "$hkt_d/stop2"
S touch "$hkt_d/stop2"
grep -q '^pam_authenticate 0' "$hkt_d/s2" && fail homekey-wrong-password "auth accepted" || { [ "$(hk_status key_loaded)" = False ] && pass homekey-wrong-password || fail homekey-wrong-password "key loaded"; }
S faillock --user hkt --reset >/dev/null 2>&1
# The recovery phrase gives a new password, which then opens the home
printf 'hkt\n%s\n%s\n' "$PH" "$HP2" > "$hkt_d/recover"
r=$(Sf "$hkt_d/recover" "$HK" recover)
[ "$(echo "$r" | wj 'd["ok"]')" = True ] && pass homekey-recover || fail homekey-recover "$r"
hkt_login "$HP2" "$hkt_d/s3" "$hkt_d/stop3"
grep -q '^pam_open_session 0' "$hkt_d/s3" && grep -qx 'locked ' "$hkt_d/s3" && pass homekey-recovered-login || fail homekey-recovered-login "$(tr '\n' ' ' < "$hkt_d/s3")"
hkt_logout "$hkt_d/stop3"
# The first change of a password an administrator chose (create --must-change, as osyr people add): the same one again
# is refused and the flag stays; a new one clears it and replaces the recovery phrase (through sudo the new phrase is in
# the answer): the phrase the administrator saw no longer opens the home, the new one does
HM1='hkm first password 1'; HM2='hkm second password 2'; HM3='hkm third password 3'
S userdel hkm >/dev/null 2>&1; S useradd -M -G osyr-people hkm
S -v; r=$(printf '%s\n' "$HM1" | sudo -n sh -c "$HK create hkm --must-change 3>/run/hkm-phrase"); PHM=$(S cat /run/hkm-phrase)
r1=$(printf '%s\n%s\n' "$HM1" "$HM1" | sudo -n sudo -u hkm sudo -n "$HK" passwd)
hkm_must() { S "$HK" status hkm | wj "d['people'][0]['must_change']"; }
[ "$(echo "$r1" | jcode)" = SAME_PASSWORD ] && [ "$(hkm_must)" = True ] && pass homekey-first-same-refused \
    || fail homekey-first-same-refused "$r $r1"
S -v; r2=$(printf '%s\n%s\n' "$HM1" "$HM2" | sudo -n sudo -u hkm sudo -n "$HK" passwd)
NPH=$(echo "$r2" | wj 'd.get("phrase", "")')
[ "$(echo "$r2" | jcode)" = OK ] && [ -n "$NPH" ] && [ "$NPH" != "$PHM" ] && [ "$(hkm_must)" = False ] \
    && pass homekey-first-new-phrase || fail homekey-first-new-phrase "$(echo "$r2" | jcode) must=$(hkm_must)"
S -v; r3=$(printf 'hkm\n%s\n%s\n' "$PHM" "$HM3" | sudo -n "$HK" recover)
[ "$(echo "$r3" | jcode)" = BAD_SECRET ] && pass homekey-first-admin-phrase-stops || fail homekey-first-admin-phrase-stops "$r3"
S -v; r4=$(printf 'hkm\n%s\n%s\n' "$NPH" "$HM3" | sudo -n "$HK" recover)
[ "$(echo "$r4" | jcode)" = OK ] && pass homekey-first-new-phrase-opens || fail homekey-first-new-phrase-opens "$r4"
hidm=$(S "$HK" status hkm | wj "d['people'][0]['home_id']"); humid=$(id -u hkm)
S "$HK" lock hkm >/dev/null; S userdel hkm
S rm -rf /home/hkm "/home/.osyr-state/homekeys/$hidm.json" /run/hkm-phrase
S sh -c "rm -f /run/osyr-homekey/tries/$humid.*"     # (root's folder: the glob expanded as root)
unset NPH PHM
# The timer is there
systemctl is-active -q osyr-homekey-sweep.timer && pass homekey-sweep-timer || fail homekey-sweep-timer "$(systemctl is-active osyr-homekey-sweep.timer)"
# Clean up: the person, the home, the key file
hid=$(S "$HK" status hkt | wj "d['people'][0]['home_id']")
S "$HK" lock hkt >/dev/null; S userdel hkt; S rm -rf /home/hkt "/home/.osyr-state/homekeys/$hid.json" /run/hkt-* /run/osyr-homekey/tries/$huid
rm -rf "$hkt_d"
fi
# --- E end ---

# --- [home-locks-at-logout] A person's home is locked the moment their last session ends (docs/MULTIUSER-PLAN.md 2.3.2)
# Two real logins of a new person, "hkl", through /bin/login (each on a terminal of its own, started by systemd: from
# inside this console's session logind would register no new one, so [homekey] cannot see this). The first log-out leaves
# the home open; when the second login program has ended, the key is gone and so is a program left running. The minute's
# sweep is stopped meanwhile, so it cannot do the work. On the USB stick, whose /home has no encryption, a small
# encrypted file system is put over /home for the check, with this person's own home still in its place.
HKL=/usr/lib/osyr/osyr-homekey; hkl_over=
if ! S test -d /home/.osyr-state; then
    hkl_over=1
    S sh -c "mkdir -p /run/hkl-old && mount --bind /home /run/hkl-old && truncate -s 512M /var/tmp/hkl.img \
        && mkfs.ext4 -q -O encrypt /var/tmp/hkl.img && mount -o loop /var/tmp/hkl.img /home \
        && mkdir -m 700 /home/.osyr-state '$HOME' && mount --bind '/run/hkl-old/${HOME#/home/}' '$HOME'" \
        || fail home-locks-setup "no encrypted file system over /home"
fi
S systemctl stop osyr-homekey-sweep.timer osyr-homekey-sweep.service
# (not `S tee`: S gives the password on stdin, so a here-document would not arrive)
hkl_py=$(mktemp /tmp/hkl-XXXXXX.py); cat > "$hkl_py" <<'PY'
import os, pty, select, sys, time
sys.path.insert(0, "/usr/lib/osyr")
from osyr import homekey
hk = homekey.Homekey(); acc = hk.account(name="hkl"); ident = bytes.fromhex(hk.find(acc)[1]["key_id"])
key = lambda: hk.sys.kernel.key_status(ident)
def expect(fd, pat, secs):
    buf, end = b"", time.time() + secs
    while time.time() < end and pat not in buf:
        if select.select([fd], [], [], 1)[0]:
            try: buf += os.read(fd, 4096)
            except OSError: break
    return pat in buf
def login():
    pid, fd = pty.fork()
    if pid == 0: os.execv("/bin/login", ["login"])
    expect(fd, b"login: ", 60); os.write(fd, b"hkl\n")
    expect(fd, b"assword: ", 60); os.write(fd, b"hkl first password 1\n")
    for _ in range(40):
        try: os.write(fd, b"echo SHELL''-UP\n")
        except OSError: break
        if expect(fd, b"SHELL-UP", 3): return pid, fd
    print("no shell"); sys.exit(1)
def logout(pid, fd):
    os.write(fd, b"exit\n"); t = time.time()
    expect(fd, b"\0never", 90)       # (read until the terminal closes)
    os.waitpid(pid, 0); return time.time() - t
a, b = login(), login()
print("open", key())
logout(*a); print("one-left", key())
os.write(b[1], b"setsid sleep 600 >/dev/null 2>&1 &\n"); time.sleep(2)
t = logout(*b)
print("after", key(), len([p for p in os.listdir("/proc") if p.isdigit() and acc.uid in homekey.proc_uids(f"/proc/{p}/status")]))
print(f"INFO home-locks-at-logout: the last log-out took {t:.1f} s")
# A login after the lock: WirePlumber starts again while the home is locked; once it is open it must run with its state
# folder (osyr-user-units restarts it). The wait is past logind's UserStopDelaySec, so the user manager is a new one.
time.sleep(15)
c = login()
os.write(c[1], b"sh /run/hkl-wp.sh >/tmp/hkl-wp.$$ 2>&1; cat /tmp/hkl-wp.$$; rm /tmp/hkl-wp.$$; echo WP''-END\n")
buf, end = b"", time.time() + 120
while time.time() < end and b"WP-END" not in buf:
    if select.select([c[1]], [], [], 1)[0]:
        try: buf += os.read(c[1], 4096)
        except OSError: break
print(next((l.strip() for l in buf.decode(errors="replace").splitlines() if l.startswith("wp ")), "wp no answer"))
logout(*c)
PY
# (as hkl, in that login; the failure of the instance that started before the home opened is expected, then replaced)
hkl_wp=$(mktemp /tmp/hkl-XXXXXX.sh); cat > "$hkl_wp" <<'SH'
d=$HOME/.local/state/wireplumber
for i in $(seq 30); do
    inv=$(systemctl --user show -p InvocationID --value wireplumber.service)
    a=$(systemctl --user is-active wireplumber.service)
    lines=$(journalctl --user -u wireplumber.service -b -q -o cat --no-pager 2>/dev/null | wc -l)
    bad=$(journalctl --user -q -o cat --no-pager "_SYSTEMD_INVOCATION_ID=$inv" 2>/dev/null \
        | grep -ci 'could not save\|failed to create directory\|required key not available')
    [ -d "$d" ] && [ "$a" = active ] && [ "$lines" -gt 0 ] && [ "$bad" = 0 ] && { echo "wp ok"; exit 0; }
    sleep 2
done
echo "wp folder=$([ -d "$d" ] && echo yes || echo no) unit=$a journal-lines=$lines failures=$bad"
SH
S install -m 644 "$hkl_wp" /run/hkl-wp.sh; rm -f "$hkl_wp"
S install -m 600 "$hkl_py" /run/hkl.py; rm -f "$hkl_py"
S useradd -M -G osyr-people hkl
S sh -c "umask 077; echo 'hkl first password 1' > /run/hkl-pw; $HKL create hkl < /run/hkl-pw 3>/dev/null" >/dev/null
r=$(S systemd-run -q --wait --pipe python3 -B /run/hkl.py 2>&1)
echo "$r" | grep '^INFO '
echo "$r" | grep -qx 'open present' && echo "$r" | grep -qx 'one-left present' && pass home-open-while-a-session-lasts \
    || fail home-open-while-a-session-lasts "$r"
echo "$r" | grep -qx 'after absent 0' && pass home-locks-at-logout || fail home-locks-at-logout "$r"
echo "$r" | grep -qx 'wp ok' && pass home-sound-state-after-unlock || fail home-sound-state-after-unlock "$r"
hid=$(S "$HKL" status hkl | wj "d['people'][0]['home_id']"); huid=$(id -u hkl)
S "$HKL" lock hkl >/dev/null; S userdel hkl
S rm -rf /home/hkl "/home/.osyr-state/homekeys/$hid.json" /run/hkl.py /run/hkl-wp.sh /run/hkl-pw "/run/osyr-homekey/tries/$huid.open"
[ -n "$hkl_over" ] && S sh -c "umount '$HOME'; umount /home || umount -l /home; umount /run/hkl-old; rmdir /run/hkl-old; rm -f /var/tmp/hkl.img"
S systemctl start osyr-homekey-sweep.timer

# --- [secstatus] osyr security status on the image's real values (docs/HARDENING-SPEC.md, part A) -------------
# As the person and with sudo. Asserted: the JSON parses, every check `osyr security list` marks `ships` passes or is
# not applicable, and with sudo none is unknown. Only reported (INFO, never asserted): the checks that do not ship, so
# that the log shows what the hardening branch changed.
# The image as it ships has the factory password (osyr/osyr) on the person and on root, and tests/run.py changes it only
# after these sections ('firstboot', which also locks root). So with PW=osyr the two checks that look for it must FAIL,
# saying so (they are what tells the person): login.no_factory_password ("2 account(s) ...") and admin.root_login_off
# ("root has the factory password"). With another PW (an image whose first start was done) they must pass like the rest.
ss_list=$(osyr security list --json 2>/dev/null | tail -1)
ss_user=$(osyr security status --all --json 2>/dev/null | tail -1)
ss_sudo=$(S osyr security status --all --json 2>/dev/null | tail -1)
for who in user sudo; do
    eval "doc=\$ss_$who"
    echo "$doc" | python3 -c 'import json,sys; d=json.loads(sys.stdin.read()); assert d["ok"] and len(d["data"]["checks"]) >= 42 and d["data"]["made_up"] is False' 2>/dev/null \
        && pass "secstatus-json-$who" || fail "secstatus-json-$who" "$(echo "$doc" | cut -c1-200)"
done
# (QEMU without KVM has no AES instructions: then boot.aes_ni_in_use cannot pass and is only reported)
# What this run itself left, and the check that must then fail (only with the evidence that it is the run's own):
# [update]'s test server over http and /etc/osyr/testing; [network]'s test access point, whose DHCP server listens on
# udp/67 (its .network file in /run). Anything else found by those checks still fails.
ss_env=""
[ -e /etc/osyr/testing ] && ss_env="$ss_env testing"
grep -q "^REPO=http://$HOST:" /etc/osyr/update.conf 2>/dev/null && ss_env="$ss_env http-repo"
[ -e /run/systemd/network/10-osyr-test-ap.network ] && ss_env="$ss_env test-ap"
python3 - "$ss_list" "$ss_sudo" "$([ "$PW" = osyr ] && echo factory || echo changed)" "$(grep -qw aes /proc/cpuinfo && echo aes || echo no-aes)" "$ss_env" <<'PY'
import json, sys
try:
    ships = {c["id"]: c["ships"] for c in json.loads(sys.argv[1])["data"]["checks"]}
    res = json.loads(sys.argv[2])["data"]["checks"]
except (ValueError, KeyError, TypeError) as e:   # (a line that is not JSON, or not the shape: say so, never print nothing)
    print(f"FAIL secstatus-ships-pass: the output is not the expected JSON ({type(e).__name__}): {sys.argv[2][:120]!r}")
    print("FAIL secstatus-sudo-no-unknown: the output is not the expected JSON")
    sys.exit(0)
FACTORY = {"login.no_factory_password": "2 account(s) with the factory password",
           "admin.root_login_off": "root has the factory password"}
factory = sys.argv[3] == "factory"
def wrong(c):
    if factory and c["id"] in FACTORY:     # (the factory password is still there: these must find it)
        return not (c["state"] == "fail" and c["found"] == FACTORY[c["id"]])
    if c["id"] == "boot.aes_ni_in_use" and sys.argv[4] == "no-aes":
        return False
    env = sys.argv[5].split()
    if c["state"] == "fail" and (c["id"] == "updates.not_testing" and "testing" in env
                                 or c["id"] == "updates.https_only" and "http-repo" in env
                                 or c["id"] == "network.no_open_listeners" and "test-ap" in env and c["found"] == "udp/67"):
        print(f"INFO secstatus {c['id']}=fail from this run's own test setup ({c['found']})")
        return False
    return ships.get(c["id"]) and c["state"] not in ("pass", "na")
bad = [f'{c["id"]}={c["state"]} ({c["found"]})' for c in res if wrong(c)]
bad += [f"{i}=missing" for i in FACTORY if factory and i not in {c["id"] for c in res}]
unk = [f'{c["id"]} ({c["found"]})' for c in res if c["state"] == "unknown"]
print("PASS secstatus-ships-pass" if not bad else "FAIL secstatus-ships-pass: " + "; ".join(bad))
print("PASS secstatus-sudo-no-unknown" if not unk else "FAIL secstatus-sudo-no-unknown: " + "; ".join(unk))
for c in res:
    if not ships.get(c["id"]):
        print(f'INFO secstatus {c["id"]} {c["state"]} ({c["found"]}) plan {c["plan"]}')
d = json.loads(sys.argv[2])["data"]
print(f'INFO secstatus score {d["score"]} ({d["passed"]} of {d["total"]})')
PY
# --- M7 begin ---
# The people's checks (docs/MULTIUSER-PLAN.md 2.7) on an installed, encrypted machine with two people. With sudo: each of
# them is present and passes (or is `na`: no one is asked on the USB stick). As an ordinary person (not in wheel): no
# other person's name anywhere in the output. An administrator sees every person's row but is never told a name either.
ss_people_ids="login.people_homes_encrypted login.people_recovery login.people_homes_private login.no_linger login.no_password_ageing login.no_stale_keys login.no_busy_homes login.pam_password_deny login.pam_homekey_placement login.people_device_groups admin.admins_are_people admin.passwd_not_setuid boot.no_disk_swap boot.aes_ni_in_use assistant.model_only_via_guard assistant.slot_cache_empty"
grep -qw aes /proc/cpuinfo || ss_people_ids=$(echo "$ss_people_ids" | sed 's/ boot.aes_ni_in_use//')   # (QEMU without KVM: no AES)
python3 - "$ss_sudo" "$ss_people_ids" <<'PY'
import json, sys
try:
    res = {c["id"]: c for c in json.loads(sys.argv[1])["data"]["checks"]}
except Exception as e:
    print(f"FAIL secstatus-people-pass: not the expected JSON ({type(e).__name__})")
    sys.exit(0)
bad = [f'{i} {res[i]["state"]} ({res[i]["found"]})' if i in res else f"{i} missing" for i in sys.argv[2].split()
       if i not in res or res[i]["state"] not in ("pass", "na")]
print("PASS secstatus-people-pass" if not bad else "FAIL secstatus-people-pass: " + "; ".join(bad))
kdf = res.get("boot.kdf_measured")
print(f'INFO secstatus boot.kdf_measured {kdf and kdf["state"]} ({kdf and kdf["found"]})')
PY
ss_names=$(awk -F: '$1 == "osyr-people" {gsub(",", " ", $4); print $4}' /etc/group)  # (the image has no getent)
if id -nG | tr ' ' '\n' | grep -qx wheel; then
    echo "INFO secstatus-no-other-names: the person is an administrator, not asserted"
else
    others=$(for n in $ss_names; do [ "$n" != "$(id -un)" ] && echo "$n"; done)
    if [ -z "$others" ]; then
        echo "INFO secstatus-no-other-names: no other person on this machine"
    else
        leak=""
        for n in $others; do echo "$ss_user" | grep -q "$n" && leak="$leak $n"; done
        [ -z "$leak" ] && pass "secstatus-no-other-names" || fail "secstatus-no-other-names" "another person's name in the output"
    fi
fi
# --- M7 end ---

# --- [other-browser] OSYR Browser, part of the image: its folder, its files, its launcher (docs/FIREFOX-MAIN-PLAN.md) --
# Nothing is downloaded. The launcher starts it with the network off, on a profile seeded with the old copy of the
# extension, which must go while the rest of the profile stays.
OB=/usr/lib/osyr-browser
OBP=$HOME/.local/share/falken/other-browser/profile
[ -x $OB/osyr-browser ] && [ -x $OB/osyr-browser-bin ] && pass ob-program || fail ob-program "$(ls -l $OB 2>&1 | head -5)"
bad=$(find $OB \( ! -user root -o -perm /022 \) ! -type l 2>&1 | head -3)
[ -z "$bad" ] && [ "$(stat -c '%U %a' $OB)" = "root 755" ] && pass ob-root-owned || fail ob-root-owned "$(stat -c '%U %a' $OB 2>&1) $bad"
[ ! -e /usr/bin/osyr-browser ] && pass ob-no-path-link || fail ob-no-path-link "$(ls -l /usr/bin/osyr-browser 2>&1)"
python3 -I -c 'import configparser, json
r = json.load(open("/usr/share/osyr/browser/release.json"))
a = configparser.ConfigParser(interpolation=None, strict=False); a.read("/usr/lib/osyr-browser/application.ini")
assert r["version"] == a["App"]["Version"] + "esr" and r["build_id"] == a["App"]["BuildID"]' \
    && pass ob-version-is-release-json || fail ob-version-is-release-json "$(cat /usr/share/osyr/browser/release.json 2>&1 | tr '\n' ' ')"
[ "$(stat -c '%U %a' $OB/browser/extensions/falken-browser@osyr.org.xpi 2>&1)" = "root 644" ] \
    && pass ob-extension-in-app || fail ob-extension-in-app "$(ls -l $OB/browser/extensions 2>&1 | tr '\n' ' ')"
python3 -I -c 'import json; p=json.load(open("/etc/osyr-browser/policies/policies.json"))["policies"]
assert p["DisableAppUpdate"] and not p["PasswordManagerEnabled"] and p["DisableDeveloperTools"]
assert "falken-browser@osyr.org" not in p["ExtensionSettings"]' && pass ob-policies || fail ob-policies "$(head -c 200 /etc/osyr-browser/policies/policies.json 2>&1)"
left=""
for f in /etc/systemd/system/osyr-firefox-update.timer /etc/systemd/system/osyr-firefox-update@.service \
    /etc/tmpfiles.d/osyr-firefox.conf /etc/sudoers.d/zz-osyr-firefox /usr/lib/osyr/osyr-firefox-update \
    /usr/share/osyr/firefox /etc/firefox/policies; do [ -e "$f" ] && left="$left $f"; done
[ -z "$left" ] && ! systemctl cat osyr-firefox-update.timer >/dev/null 2>&1 && pass ob-no-updater || fail ob-no-updater "${left:-the timer unit is known}"
miss=""; for l in libgtk-3.so.0 libgdk-3.so.0 libgdk_pixbuf-2.0.so.0 libatk-1.0.so.0 libXcomposite.so.1 libXcursor.so.1 libXi.so.6; do
    [ -e /usr/lib/$l ] || miss="$miss $l"; done
[ -z "$miss" ] && pass ob-image-libraries || fail ob-image-libraries "missing:$miss"
code=$(osyr update browser status --json | jcode)
case "$code" in OK|OTHER_BROWSER_LATE) pass ob-status ;; *) fail ob-status "$code" ;; esac
code=$(osyr update other-browser status --json | jcode)
[ "$code" = COMMAND_MOVED ] && pass ob-old-words || fail ob-old-words "$code"
# the assistant's guard refuses a second copy with remote control on the person's profile
for c in "$OB/osyr-browser --remote-debugging-port 9222 --profile $OBP" "$OB/osyr-browser --marionette --profile $OBP"; do
    cls=$(python3 -I -c 'import sys; sys.path.insert(0, "/usr/lib/osyr"); from osyr import shellguard; print(shellguard.classify(sys.argv[1])["class"])' "$c")
    [ "$cls" = block ] && pass ob-guard-remote-control || fail ob-guard-remote-control "$cls: $c"
done
# (the serial console's login has no session variables: the launcher refuses to start without WAYLAND_DISPLAY)
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
mkdir -p "$OBP/extensions"; chmod 700 "$HOME/.local/share/falken" "$HOME/.local/share/falken/other-browser" "$OBP"
echo seeded > "$OBP/extensions/falken-browser@osyr.org.xpi"; echo kept > "$OBP/ob-marker"
obnet=$(ip -o link show up | awk -F': ' '$2 != "lo" {print $2}' | cut -d@ -f1)
for n in $obnet; do S ip link set dev "$n" down; done
/usr/lib/osyr/osyr-other-browser; echo "INFO ob-launcher exit $?"
# (without KVM its first window takes about two minutes)
i=0; while [ $i -lt 60 ] && ! swaymsg -t get_tree | grep -q '"app_id": "osyr-browser"'; do sleep 3; i=$((i + 1)); done
tree=$(swaymsg -t get_tree)
echo "$tree" | grep -q '"app_id": "osyr-browser"' && pass ob-opens-without-network \
    || fail ob-opens-without-network "$(echo "$tree" | grep -o '"app_id": "[^"]*"' | sort -u | tr '\n' ' ') $(tail -n 3 "$HOME/.local/state/osyr/other-browser.log" | tr '\n' ' ')"
for n in $obnet; do S ip link set dev "$n" up; done
i=0; while [ $i -lt 60 ] && ! ip route | grep -q '^default'; do sleep 1; i=$((i + 1)); done
sleep 10
fpid=$(pgrep -u "$(id -u)" -o -f "^$OB/osyr-browser(-bin)? --no-remote --profile" 2>/dev/null)
fargs=$(tr '\0' ' ' < /proc/${fpid:-0}/cmdline 2>/dev/null)
echo "$fargs" | grep -q -- "--no-remote --profile $OBP --name osyr-browser --class osyr-browser" \
    && pass ob-launcher-words || fail ob-launcher-words "main: ${fpid:-none} $fargs"
[ ! -e "$OBP/extensions/falken-browser@osyr.org.xpi" ] && pass ob-old-extension-removed || fail ob-old-extension-removed "still there"
[ "$(cat "$OBP/ob-marker" 2>/dev/null)" = kept ] && pass ob-profile-kept || fail ob-profile-kept "the seeded file is gone"
[ "$(stat -c %a "$HOME/.local/share/falken/other-browser")" = 700 ] && pass ob-profile-hidden-place || fail ob-profile-hidden-place "$(ls -la "$HOME/.local/share/falken" 2>&1 | tr '\n' ' ')"
ss -ltnpH 2>/dev/null | grep -q '"osyr-browser' && fail ob-no-listening-port "$(ss -ltnpH | grep osyr-browser)" || pass ob-no-listening-port
OSYR_CHAT_SESSION=/tmp/x /usr/lib/osyr/osyr-other-browser https://example.org 2>/dev/null && fail ob-no-address-from-assistant "accepted" || pass ob-no-address-from-assistant
obstop=$(osyr app stop "OSYR Browser" --force --json 2>&1 | tail -c 200)
# (it ends by itself after its windows close, writing what it restores: slow without KVM; waited for, up to 60 s)
i=0; while [ $i -lt 30 ] && pgrep -u "$(id -u)" -f "$OB/osyr-browser" >/dev/null; do sleep 2; i=$((i + 1)); done
pgrep -u "$(id -u)" -f "$OB/osyr-browser" >/dev/null && fail ob-app-stop "still running after 60 s: $obstop $(pgrep -u "$(id -u)" -af "$OB/osyr-browser" | head -n 3 | cut -c1-200 | tr '\n' ' ')" || pass ob-app-stop
echo "INFO ob-app-stop said: $obstop; ended after about $((i * 2)) s"
rm -f "$OBP/ob-marker"

# --- [fx-restore] The other browser's windows come back after an orderly end (osyr/other_browser.py quit_in_order) -------
# (the person's setting is written in its profile while it is closed)
[ "$(systemctl is-active "osyr-other-browser-quit@$(id -u).service")" = active ] && pass fxr-unit \
    || fail fxr-unit "$(systemctl status "osyr-other-browser-quit@$(id -u).service" 2>&1 | head -5 | tr '\n' ' ')"
fxs=$(systemctl list-units --type=scope --no-legend 'session-*.scope' | awk '{print $1; exit}')
systemctl show -p Before --value "$fxs" | grep -q osyr-session-end.target && pass fxr-scope-order \
    || fail fxr-scope-order "$fxs: $(systemctl show -p Before --value "$fxs" 2>&1)"
# (the socket is this section's own to find: run alone it was skipped without a word, 28 Dec 2026)
export SWAYSOCK=${SWAYSOCK:-$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1)} WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
[ -n "$SWAYSOCK" ] || fail fxr-desktop "no sway socket"
if [ -x /usr/lib/osyr-browser/osyr-browser ] && [ -n "$SWAYSOCK" ]; then
    fxp=$HOME/.local/share/falken/other-browser/profile
    fxwins() { swaymsg -r -t get_tree | python3 -c '
import json, sys
stack, out = [(json.load(sys.stdin), None)], []
while stack:
    n, ws = stack.pop()
    ws = n["name"] if n.get("type") == "workspace" else ws
    stack += [(c, ws) for c in n.get("nodes", []) + n.get("floating_nodes", [])]
    if n.get("app_id") == "osyr-browser": out.append(ws)
print(len(out), len(set(out)))'; }
    fxwait() { i=0; while [ $i -lt 60 ] && [ "$(fxwins | cut -d' ' -f1)" != "$1" ]; do sleep 2; i=$((i + 1)); done; }
    /usr/lib/osyr/osyr-other-browser --quit
    mkdir -p "$fxp"; echo 'user_pref("browser.startup.page", 3);' >> "$fxp/prefs.js"
    /usr/lib/osyr/osyr-other-browser; fxwait 1; sleep 5
    swaymsg '[app_id="osyr-browser"] focus' >/dev/null; wtype -M ctrl -k n -m ctrl; fxwait 2; sleep 20
    # (an empty window is not kept: each shows a page)
    # (the windows' own ids, from the tree: a grep around "app_id" found none, and nothing was typed, 28 Dec 2026)
    fxids() { swaymsg -r -t get_tree | python3 -c '
import json, sys
stack = [json.load(sys.stdin)]
while stack:
    n = stack.pop()
    stack += n.get("nodes", []) + n.get("floating_nodes", [])
    if n.get("app_id") == "osyr-browser": print(n["id"])'; }
    # (what the browser saved: each window's page, from its mozLz4 file; said in the log before and after)
    fxsaved() { python3 -I - "$fxp" <<'FXEOF'
import json, os, sys
def lz4(d):
    o, i = bytearray(), 0
    def size(n, i):
        while n >= 15:
            b = d[i]; i += 1; n += b
            if b != 255: break
        return n, i
    while i < len(d):
        t = d[i]; i += 1
        n, i = size(t >> 4, i)
        o += d[i:i + n]; i += n
        if i >= len(d): break
        back = d[i] | d[i + 1] << 8; i += 2
        n, i = size(t & 15, i)
        for _ in range(n + 4): o.append(o[-back])
    return bytes(o)
for name in ("sessionstore.jsonlz4", "sessionstore-backups/recovery.jsonlz4"):
    try:
        with open(os.path.join(sys.argv[1], name), "rb") as f:
            s = json.loads(lz4(f.read()[12:]))
        page = lambda w: [t["entries"][t.get("index", 1) - 1]["url"] if t.get("entries") else "-" for t in w["tabs"]]
        print(name, "windows", [page(w) for w in s["windows"]], "closed", len(s.get("_closedWindows", [])), end="; ")
    except (OSError, ValueError, KeyError, IndexError):
        print(name, "none", end="; ")
FXEOF
    }
    fxtitled() { swaymsg -r -t get_tree | grep -c '"name": "Licenses'; }
    : > /tmp/fxstamp
    # (a window whose address bar was not ready yet misses the words, without KVM: typed again, three times at most)
    for fxtry in 1 2 3; do
        for fxc in $(fxids); do
            swaymsg "[con_id=$fxc app_id=osyr-browser] focus" >/dev/null 2>&1 || continue
            sleep 1; wtype -M ctrl -k l -m ctrl; wtype 'about:license'; wtype -k Return; sleep 4
        done
        sleep 4
        echo "INFO fxr-typed try $fxtry: windows $(fxwins), titled $(fxtitled)"
        [ "$(fxtitled)" = 2 ] && break
    done
    [ "$(fxwins | cut -d' ' -f1)" = 2 ] && [ "$(fxtitled)" = 2 ] && pass fxr-two-windows-shown \
        || fail fxr-two-windows-shown "windows $(fxwins), titled $(fxtitled)"
    # (the browser saves some seconds after a change, far later without KVM: its next save is waited for, up to 120 s.
    # A window showing only the new-tab page is not one Firefox brings back, hence the page typed above)
    i=0; while [ $i -lt 24 ] && ! [ "$fxp/sessionstore-backups/recovery.jsonlz4" -nt /tmp/fxstamp ]; do sleep 5; i=$((i + 1)); done
    sleep 16
    echo "INFO fxr-saved-before-quit $(fxsaved)"
    # (without KVM closing a window can take longer than quit_in_order's three seconds: it then ends the browser with
    # SIGTERM and keeps the save from before; no final state is written then, and fxr-restored says whether all came back)
    /usr/lib/osyr/osyr-other-browser --quit; fxq=$(grep '"ev": "quit"' "$HOME/.local/state/osyr/other-browser.log" | tail -n 1)
    case $fxq in
        *'"code": "OK"'*) pass fxr-quit
            grep -q final-state-write-complete "$fxp/sessionCheckpoints.json" && pass fxr-final-state || fail fxr-final-state "$(cat "$fxp/sessionCheckpoints.json" 2>&1)" ;;
        *'"code": "TERMINATED"'*) pass fxr-quit; echo "INFO fxr-quit ended with SIGTERM: $fxq" ;;
        # (every window closed and the browser still writing its final state after 15 s: the same, without KVM)
        *'"code": "STILL_RUNNING"'*'"left": 0,'*) pass fxr-quit; echo "INFO fxr-quit still writing: $fxq" ;;
        *) fail fxr-quit "$(tail -n 2 "$HOME/.local/state/osyr/other-browser.log" | tr '\n' ' ')" ;;
    esac
    echo "INFO fxr-saved-after-quit $(fxsaved) $(grep '"ev": "quit"' "$HOME/.local/state/osyr/other-browser.log" | tail -n 1)"
    /usr/lib/osyr/osyr-other-browser; fxwait 2; got=$(fxwins)
    [ "$got" = "2 1" ] && pass fxr-restored || fail fxr-restored "windows, workspaces: $got; saved $(fxsaved) $(tail -n 2 "$HOME/.local/state/osyr/other-browser.log" | tr '\n' ' ')"
    /usr/lib/osyr/osyr-other-browser --quit
fi

# --- [other-browser-b] The other browser, phase B (B1 + B5): the real Firefox, our extension, its host, the link, the tools
# (docs/OTHER-BROWSER-PHASE-B.md, "To verify in the VM (B1)" and section 10). Only with OTHER_BROWSER_NET=1 (long, and
# uBlock comes from addons.mozilla.org); the browser and our extension, in its own folder, are the image's. There is no
# setting any more: with the browser in the image the tools always work on it (docs/FIREFOX-MAIN-PLAN.md, stage 3; the
# assistant's permission each time is [browser-grants]). The tools here are the real ones (osyr browser ...) run as the
# person's own command, in the foreground of this terminal, so they need no grant; anything that acts in a page or on a
# tab is still asked (--confirm). The person's open is the launcher's: always a new tab. cog is still in the image for
# its own entry points (OSYR_BROWSER_KEEP=cog). Many INFO lines: process tree, arguments, logs.
if [ "${OTHER_BROWSER_NET:-0}" = 1 ]; then
export SWAYSOCK=$(ls /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
unset OSYR_BROWSER_KEEP
OBB=/tmp/obb; rm -rf $OBB; mkdir -p $OBB/www
FFB=/usr/lib/osyr-browser
PROF=$HOME/.local/share/falken/other-browser/profile
LINKLOG=$HOME/.local/state/falken/browser-link.log
HOSTLOG=$HOME/.local/state/falken/browser-host.log
FFLOG=$HOME/.local/state/osyr/other-browser.log
ECONF=$HOME/.local/share/falken/browser/engine.conf
cat > $OBB/obb.py <<'OBBEOF'
import json, os, socket, struct, subprocess, sys, time
MAN = "/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json"
HOST = "/usr/lib/falken/apps/browser/falken-browser-host"
EXT = "falken-browser@osyr.org"
RUN = os.environ["XDG_RUNTIME_DIR"]


def proc(pid):
    d = {"pid": pid}
    try:
        with open(f"/proc/{pid}/stat") as f:
            st = f.read()
        d["ppid"] = int(st.rsplit(")", 1)[1].split()[1])
        d["uid"] = os.stat(f"/proc/{pid}").st_uid
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            d["argv"] = [a.decode("utf-8", "replace") for a in f.read().rstrip(b"\0").split(b"\0")]
        try:
            d["exe"] = os.readlink(f"/proc/{pid}/exe")
        except OSError as e:
            d["exe"] = f"?{e.errno}"
    except (OSError, ValueError, IndexError):
        return None
    return d


def short(d, n=12):
    if not d:
        return None
    return {"pid": d["pid"], "ppid": d.get("ppid"), "uid": d.get("uid"), "exe": d.get("exe"),
            "argv": [a[:120] for a in d.get("argv", [])[:n]] + (["..."] if len(d.get("argv", [])) > n else [])}


def pids():
    return [int(n) for n in os.listdir("/proc") if n.isdigit()]


def mine():
    return [d for d in (proc(p) for p in pids()) if d and d["uid"] == os.getuid()]


def firefoxes():
    return [d for d in mine() if d["exe"].startswith("/usr/lib/osyr-browser/")]


def res(name, ok, detail=""):
    print(f"PASS {name}" if ok else f"FAIL {name}: " + str(detail).replace("\n", " ")[:400])


def cmd_procs(tag):
    for d in firefoxes():
        print(f"INFO obb-proc[{tag}] " + json.dumps(short(d, 40)))
    for d in mine():
        if HOST in d["argv"][:3]:
            print(f"INFO obb-proc[{tag}] host " + json.dumps(short(d)))
    return 0


def cmd_watchhost(secs, want_parent=None):
    """Polls /proc for the host's processes; for each new one: its argv, exe, parent, grandparent."""
    seen, end, first = {}, time.time() + float(secs), None
    while time.time() < end:
        for p in pids():
            if p in seen:
                continue
            d = proc(p)
            if not d or HOST not in d["argv"][:3]:
                continue
            par = proc(d["ppid"])
            gp = proc(par["ppid"]) if par else None
            seen[p] = 1
            print("INFO obb-host-seen " + json.dumps({"host": short(d), "parent": short(par, 40),
                                                      "grandparent": short(gp, 40)}))
            if first is None and (want_parent is None or d["ppid"] == int(want_parent)):
                first = time.time()
        if first is not None and time.time() - first > 3:
            break
        time.sleep(0.05)
    print(f"INFO obb-host-seen count {len(seen)}")
    return 0 if seen else 1


def ensure_link():
    """The link runs: started as the app starts it (it ends by itself 15 s after its last host, tab or page)."""
    path = os.path.join(RUN, "falken", "browser", "control.sock")
    for i in range(100):
        s = socket.socket(socket.AF_UNIX)
        try:
            s.connect(path)
            s.close()
            return path
        except OSError:
            s.close()
            if i == 0:
                subprocess.Popen([sys.executable, "-I", "-B", "/usr/lib/falken/apps/browser/browser_link.py"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
            time.sleep(0.1)
    return path


def ctl(req, timeout=40):
    path = ensure_link()
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(timeout)
    s.connect(path)
    s.sendall(json.dumps(req).encode() + b"\n")
    buf = b""
    while not buf.endswith(b"\n"):
        c = s.recv(1 << 20)
        if not c:
            break
        buf += c
    s.close()
    return json.loads(buf.decode())


def cmd_host(secs):
    """Waits until the link has Firefox's host (it answers its tab list)."""
    end = time.time() + float(secs)
    while True:
        try:
            r = ctl({"op": "firefox", "tabs": "list", "timeout": 5}, 20)
        except (OSError, ValueError) as e:
            r = {"error": str(e)}
        if r.get("ok"):
            print("INFO obb-host-linked")
            return 0
        if time.time() >= end:
            print("INFO obb-host-none " + json.dumps(r)[:300])
            return 1
        time.sleep(3)


def hello_frame():
    b = json.dumps({"hello": "falken-browser", "proto": 1, "version": "0.1"}).encode()
    return struct.pack("=I", len(b)) + b


def cmd_impostor_host():
    """The real host file with the right arguments, started by this program (not Firefox), saying the right hello."""
    p = subprocess.Popen([HOST, MAN, EXT], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    p.stdin.write(hello_frame())
    p.stdin.flush()
    time.sleep(10)
    print("INFO obb-impostor-host " + json.dumps(short(proc(p.pid))))
    p.stdin.close()
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
    return 0


def cmd_impostor_sock():
    """A program of the person's that connects to engine.sock itself and says the host's hello."""
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(15)
    try:
        s.connect(os.path.join(RUN, "falken", "browser", "engine.sock"))
        s.sendall(json.dumps({"hello": "firefox", "proto": 1, "ext": EXT, "version": "0.1"}).encode() + b"\n")
        s.sendall(json.dumps({"event": "docs", "tab": 9999, "docs": ["a" * 32], "url": "http://127.0.0.1:8765/"}).encode() + b"\n")
        got = s.recv(100)
        print("INFO obb-impostor-sock closed by the link" if not got else "INFO obb-impostor-sock got " + repr(got[:100]))
    except OSError as e:
        print("INFO obb-impostor-sock " + str(e))
    return 0


def addons(profile):
    try:
        with open(os.path.join(profile, "extensions.json")) as f:
            return json.load(f).get("addons", [])
    except (OSError, ValueError):
        return None


def cmd_ext(profile, tag="ext"):
    a = addons(profile)
    if a is None:
        print(f"INFO obb-{tag} no extensions.json")
        return 1
    for x in a:
        if x.get("location", "").startswith("app-builtin"):
            continue
        keep = {k: x.get(k) for k in ("id", "version", "location", "active", "userDisabled", "appDisabled",
                                      "signedState", "manifestVersion", "sourceURI", "installTelemetryInfo",
                                      "incognito")}
        print(f"INFO obb-{tag} " + json.dumps(keep)[:900])
    return 0


def active(profile, ext):
    return any(x.get("id") == ext and x.get("active") for x in (addons(profile) or []))


def cmd_wait_ext(profile, secs, ext=EXT):
    end = time.time() + float(secs)
    while time.time() < end:
        if active(profile, ext):
            return 0
        time.sleep(3)
    return 1


def cmd_main(prog, profile):
    """The main process of the Firefox on this profile: its argv (the launcher's, unchanged: check 4) and its exe."""
    mains = [d for d in firefoxes() if "-contentproc" not in d["argv"] and any(a == profile for a in d["argv"])]
    for d in mains:
        print("INFO obb-main " + json.dumps(short(d, 40)))
    if len(mains) != 1:
        res("obb-main-cmdline-unchanged", False, f"{len(mains)} main processes")
        return 1
    m = mains[0]
    want = [prog, "--no-remote", "--profile", profile, "--name", "osyr-browser", "--class", "osyr-browser"]
    res("obb-main-cmdline-unchanged", m["argv"][:len(want)] == want and len(m["argv"]) <= len(want) + 1,
        json.dumps(m["argv"])[:400])
    print(f"INFO obb-main-exe {m['exe']} argv0 {m['argv'][0]}")
    print(f"MAINPID {m['pid']}")
    return 0


def cmd_judge(main, path):
    with open(path) as f:
        hosts = [json.loads(l.split(" ", 2)[2]) for l in f if l.startswith("INFO obb-host-seen {")]
    if not hosts:
        res("obb-host-started", False, "Firefox started no host")
        return 1
    res("obb-host-started", True)
    h = hosts[0]
    res("obb-host-argv", h["host"]["argv"] == ["/usr/bin/python3", "-IB", HOST, MAN, EXT], json.dumps(h["host"]["argv"]))
    par = h["parent"] or {}
    res("obb-host-parent-is-main", str(par.get("pid")) == main, f"parent {json.dumps(par)[:300]} main {main}")
    return 0


def sway_windows():
    t = json.loads(subprocess.run(["swaymsg", "-t", "get_tree"], capture_output=True, text=True).stdout)
    out = []
    def walk(n):
        if n.get("app_id"):
            out.append({"app_id": n["app_id"], "pid": n.get("pid"), "focused": n.get("focused"), "name": (n.get("name") or "")[:80]})
        for c in n.get("nodes", []) + n.get("floating_nodes", []):
            walk(c)
    walk(t)
    return out


def cmd_sway(tag):
    for w in sway_windows():
        print(f"INFO obb-sway[{tag}] " + json.dumps(w))
    return 0


def cmd_swaypid(main):
    ws = [w for w in sway_windows() if w["app_id"] == "osyr-browser"]
    print("INFO obb-sway-firefox " + json.dumps(ws))
    res("obb-sway-pid-is-main", bool(ws) and all(str(w["pid"]) == main for w in ws), json.dumps(ws))
    return 0


def cmd_focused():
    f = [w["app_id"] for w in sway_windows() if w["focused"]]
    print(f[0] if f else "")
    return 0


def cmd_item(path, word):
    """The number of the read's item whose line has these words (the read's JSON in a file), or nothing."""
    try:
        d = json.loads(open(path).read().strip().splitlines()[-1])
        for line in d["data"]["items"]:
            if word in line:
                print(line.split(" ", 1)[0])
                return 0
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        pass
    return 1


cmd = sys.argv[1]
sys.exit({"procs": lambda: cmd_procs(sys.argv[2]), "watchhost": lambda: cmd_watchhost(*sys.argv[2:]),
          "host": lambda: cmd_host(sys.argv[2]), "impostor-host": cmd_impostor_host,
          "impostor-sock": cmd_impostor_sock, "ext": lambda: cmd_ext(*sys.argv[2:]),
          "wait-ext": lambda: cmd_wait_ext(*sys.argv[2:]), "main": lambda: cmd_main(*sys.argv[2:]),
          "judge": lambda: cmd_judge(*sys.argv[2:]), "link": lambda: ensure_link() and 0,
          "sway": lambda: cmd_sway(sys.argv[2]), "swaypid": lambda: cmd_swaypid(sys.argv[2]),
          "focused": cmd_focused, "item": lambda: cmd_item(*sys.argv[2:]),
          "fxtabs": lambda: print("INFO obb-fxtabs " + json.dumps(ctl({"op": "firefox", "tabs": "list", "timeout": 5}, 20))[:1500]) or 0}[cmd]())
OBBEOF
obb() { python3 -I $OBB/obb.py "$@"; }
since() { tail -n +"$(( $2 + 1 ))" "$1" 2>/dev/null; }
lines() { wc -l < "$1" 2>/dev/null || echo 0; }
# the tools as the person runs them; the answer's last line, retried while PAGE_NOT_READY (60 s)
# (into a file, never a pipe: a program the command started that keeps its output open cannot hold the test; and
# each call named in the log first, so that a stall shows where. --foreground: a command in a process group of its
# own would not be the person's own, and be refused for lack of the chat's grant, docs/SECURITY.md)
br() { echo "INFO obb-step browser $* $(date +%T)" >&2; bend=$(( $(date +%s) + 60 )); while :; do
    timeout --foreground -k 5 120 osyr browser "$@" --json > $OBB/br.out 2>&1 < /dev/null; bout=$(tail -n 1 $OBB/br.out)
    [ "$(echo "$bout" | jcode 2>/dev/null)" = PAGE_NOT_READY ] && [ "$(date +%s)" -lt $bend ] || break; sleep 2; done
    echo "$bout"; }
# a call that is asked first (acting in a page, a tab switched or closed): answered yes
bry() { byr=$(br "$@")
    if [ "$(echo "$byr" | jcode 2>/dev/null)" = CONFIRM_REQUIRED ]; then
        byr=$(br "$@" --confirm "$(echo "$byr" | wj 'd.get("confirm") or ""' 2>/dev/null)"); fi
    echo "$byr"; }
# a read until its text has the words (120 s); the last read in $OBB/read.json
brwait() { wend=$(( $(date +%s) + 120 )); while [ "$(date +%s)" -lt $wend ]; do br read > $OBB/read.json
    grep -q -- "$1" $OBB/read.json && return 0; sleep 2; done; return 1; }
brshort() { tail -c 300 $OBB/read.json | tr '\n' ' '; }
# (the person's open adds a tab each time: the others closed, one tab left)
bronly() { bn=0; while [ $bn -lt 12 ]; do
    bt=$(br tabs | wj 'next((t["tab"] for t in d["data"]["tabs"] if not t["current"]), "")' 2>/dev/null)
    [ -n "$bt" ] || break; bry tabs --close "$bt" >/dev/null; bn=$((bn + 1)); done; }
bropen() { br open "$1" >/dev/null; sleep 3; bronly; }
fxfocus() { swaymsg '[app_id="^osyr-browser$"] focus' >/dev/null 2>&1; sleep 2; }
cogfocus() { swaymsg '[app_id="^falken-browser\.t[0-9]+$"] focus' >/dev/null 2>&1; sleep 2; }
engine_show() { timeout --foreground -k 5 180 osyr browser engine --json > $OBB/eng.out 2>&1 < /dev/null; tail -n 1 $OBB/eng.out; }
ffstop() { osyr app stop "OSYR Browser" --force >/dev/null 2>&1; sleep 3
    for p in $(pgrep -u "$(id -u)" -f "$FFB/" 2>/dev/null); do tr '\0' ' ' < /proc/$p/cmdline | grep -q -- '-contentproc' || kill "$p" 2>/dev/null; done
    i=0; while [ $i -lt 30 ] && pgrep -u "$(id -u)" -f "$FFB/" >/dev/null; do sleep 2; i=$((i + 1)); done
    for p in $(pgrep -u "$(id -u)" -f "$FFB/" 2>/dev/null); do echo "INFO obb-left-$1 $(tr '\0' ' ' < /proc/$p/cmdline | cut -c1-120)"; done; }
echo "INFO obb-lib64 /usr/lib64 -> $(readlink /usr/lib64) /lib64 -> $(readlink /lib64); manifest $(ls -l /usr/lib/mozilla/native-messaging-hosts/ 2>&1 | tail -1)"
[ "$(stat -c %a /usr/lib/falken/apps/browser/falken-browser-host)" = 755 ] && pass obb-host-mode || fail obb-host-mode "$(ls -l /usr/lib/falken/apps/browser/falken-browser-host)"
PROG=$FFB/osyr-browser
if [ -x $PROG ]; then
pass obb-engine-installed
echo "INFO obb-version $($PROG --version 2>&1 | tail -1)"
ffstop before
# diagnostics only (the profile's user.js; nothing about extensions' signatures): the browser's console to its output
mkdir -p "$PROF"; chmod 700 "$HOME/.local/share/falken" "$HOME/.local/share/falken/other-browser" "$PROF"
# (the windows [fx-restore] left would come back and be counted as this section's tabs: no restore here)
rm -rf "$PROF/sessionstore-backups" "$PROF/sessionstore.jsonlz4"
cat > "$PROF/user.js" <<'OBBEOF'
user_pref("devtools.console.stdout.chrome", true);
user_pref("devtools.console.stdout.content", false);
user_pref("extensions.logging.enabled", true);
user_pref("browser.startup.page", 0);
OBBEOF
# the test pages, served inside the VM
cat > $OBB/www/form.html <<'OBBEOF'
<!doctype html><html><head><meta charset="utf-8"><title>OBB form</title></head><body>
<h1>B1 test page</h1><p>OBB-MARKER-7731 a page served inside the VM.</p>
<form onsubmit="return false"><label for="q">Your word</label> <input id="q" name="q" type="text">
<button type="button" id="go" onclick="document.getElementById('out').textContent='SUBMITTED '+document.getElementById('q').value">Send it</button></form>
<p id="out">nothing yet</p></body></html>
OBBEOF
for n in two three cog; do printf '<!doctype html><html><head><meta charset="utf-8"><title>OBB %s</title></head><body><p>OBB-%s-PAGE here.</p><p><a href="form.html">to the form</a></p></body></html>\n' $n $(echo $n | tr a-z A-Z) > $OBB/www/$n.html; done
printf '<!doctype html><html><head><meta charset="utf-8"><title>x</title></head><body><p>OBB-SUR-PAGE</p><script>document.title = "A\\uD800B half";</script></body></html>\n' > $OBB/www/sur.html
python3 -m http.server 8765 --bind 127.0.0.1 --directory $OBB/www >/dev/null 2>&1 &
WWW=$!
# --- 1. The person's way: the launcher, with the page's address. Firefox loads our extension (its own folder) and
# starts the host; the link accepts it, with no setting to turn on.
rm -f "$ECONF"
# what `osyr app list` says of it: installed, not running (the state is the truth, not a guess)
applist() { t0=$(date +%s); timeout -k 5 180 osyr app list --json > $OBB/apps.out 2> $OBB/apps.err < /dev/null; arc=$?
    echo "INFO obb-app-list-call exit $arc in $(( $(date +%s) - t0 ))s err: $(tail -c 400 $OBB/apps.err | tr '\n' ' ')" >&2; python3 -c 'import json,sys; d=json.loads(sys.stdin.read().strip().splitlines()[-1]); a=[x for x in d["data"]["applications"] if x["id"]=="osyr-browser"]; print(a[0].get("state"), a[0]["running"], a[0].get("also_called")) if a else print("none")' < $OBB/apps.out 2>/dev/null \
    || echo "no answer: $(tail -c 300 $OBB/apps.out | tr '\n' ' ')"; }
r=$(applist); echo "INFO obb-app-list-before $r"
[ "$r" = "installed False Firefox" ] && pass obb-app-list-installed-not-running || fail obb-app-list-installed-not-running "$r"
L0=$(lines $LINKLOG); H0=$(lines $HOSTLOG); F0=$(lines $FFLOG); T0=$(date +%s)
/usr/lib/osyr/osyr-other-browser http://127.0.0.1:8765/form.html; echo "INFO obb-launcher exit $?"
obb watchhost 300 > $OBB/watch1.txt 2>&1; cat $OBB/watch1.txt
echo "INFO obb-first-host-after $(( $(date +%s) - T0 ))s"
obb main "$PROG" "$PROF" > $OBB/main.txt 2>&1; grep -v '^MAINPID' $OBB/main.txt
MAIN=$(sed -n 's/^MAINPID //p' $OBB/main.txt)
obb judge "$MAIN" $OBB/watch1.txt
r=$(applist); echo "INFO obb-app-list-running $r"
# (where the list's time goes, with Firefox open: each part alone)
timeout -k 5 300 python3 -I -c '
import sys, time; sys.path.insert(0, "/usr/lib/osyr")
from osyr import app
for name, f in (("apps", app.all_apps), ("own_processes", app.own_processes), ("box_processes", app.box_processes),
                ("other_browser_state", app.other_browser_state)):
    t = time.time(); r = f(); print(f"INFO obb-app-list-part {name} {time.time() - t:.1f}s", len(r) if hasattr(r, "__len__") else r)
' > $OBB/parts.txt 2>&1 < /dev/null; tail -n 6 $OBB/parts.txt
[ "$r" = "installed True Firefox" ] && pass obb-app-list-running || fail obb-app-list-running "$r"
if obb wait-ext "$PROF" 120; then pass obb-extension-active
else fail obb-extension-active "the extension in the browser's folder is not active in 120 s (see INFO obb-ext)"; obb ext "$PROF" not-installed; fi
obb wait-ext "$PROF" 60 uBlock0@raymondhill.net && pass obb-ublock-still-installed || fail obb-ublock-still-installed "not active"
obb ext "$PROF"
obb procs launcher
since $FFLOG $F0 | grep -iE 'falken|xpi|signature|polic|native|install' | head -30 | cut -c1-300 | sed 's/^/INFO obb-ff-log /'
obb link
i=0; while [ $i -lt 60 ] && ! since $LINKLOG $L0 | grep -q 'engine_linked\|engine_refused'; do sleep 2; i=$((i + 1)); done
since $LINKLOG $L0 | sed 's/^/INFO obb-link-log-on /'
since $HOSTLOG $H0 | sort | uniq -c | sed 's/^/INFO obb-host-log-on-start /' | head
since $LINKLOG $L0 | grep -q engine_linked && pass obb-link-accepted-launcher-host \
    || fail obb-link-accepted-launcher-host "$(since $LINKLOG $L0 | grep engine_ | tail -2 | tr '\n' ' ')"
obb host 60
# --- 2. No setting: `engine` shows the browser, and the old words change nothing
r=$(engine_show); echo "INFO obb-engine-show $r"
echo "$r" | wj '(d["code"], d["data"]["firefox"], d["data"]["other_browser"])' | grep -qx "('OK', True, 'installed and running')" \
    && pass obb-engine-show || fail obb-engine-show "$r"
timeout --foreground -k 5 60 osyr browser engine firefox off --json > $OBB/e1.out 2>&1 < /dev/null; r=$(tail -n 1 $OBB/e1.out)
[ "$(echo "$r" | jcode)" = OK ] && echo "$r" | grep -q "no such setting" && [ ! -e "$ECONF" ] \
    && [ "$(engine_show | wj 'd["data"]["firefox"]')" = True ] && pass obb-engine-setting-gone || fail obb-engine-setting-gone "$r"
# the assistant, with no grant, reads nothing of it (the rest of the permission: [browser-grants])
r=$(FALKEN_ASSISTANT=1 timeout --foreground -k 5 120 osyr browser read --json 2>&1 < /dev/null | tail -n 1)
case $r in *NEEDS_GRANT*) pass obb-assistant-needs-grant ;; *) fail obb-assistant-needs-grant "$(echo "$r" | tail -c 300)" ;; esac
# (5) sway's pid of the Firefox window is the main process
obb swaypid "$MAIN"
obb sway linked
# --- 3. The tools act on the browser; a cog tab of its own entry points is beside it, never in the tools' way
OSYR_BROWSER_KEEP=cog br open http://127.0.0.1:8765/cog.html >/dev/null
OSYR_BROWSER_KEEP=cog brwait OBB-COG-PAGE && pass obb-cog-tab-of-its-own || fail obb-cog-tab-of-its-own "$(brshort)"
fxfocus; echo "INFO obb-focused $(obb focused)"
brwait OBB-MARKER-7731 && pass obb-fx-read || fail obb-fx-read "$(brshort)"
grep -q '127.0.0.1:8765/form.html' $OBB/read.json && pass obb-fx-read-url || fail obb-fx-read-url "$(brshort)"
cp $OBB/read.json $OBB/fxread.json
F=$(obb item $OBB/fxread.json "Your word"); B=$(obb item $OBB/fxread.json "Send it")
echo "INFO obb-fx-items field=$F button=$B $(python3 -c 'import json,sys; print(json.loads(open(sys.argv[1]).read().strip().splitlines()[-1])["data"]["items"])' $OBB/fxread.json 2>&1 | cut -c1-300)"
r=$(br fill "${F:-1}" hello-b1); echo "INFO obb-fx-fill-asks $(echo "$r" | tail -c 300)"
tok=$(echo "$r" | wj 'd.get("confirm") or ""' 2>/dev/null)
[ "$(echo "$r" | jcode)" = CONFIRM_REQUIRED ] && [ -n "$tok" ] && pass obb-fx-fill-asks-first || fail obb-fx-fill-asks-first "$(echo "$r" | tail -c 200)"
r=$(br fill "${F:-1}" hello-b1 --confirm "$tok"); echo "INFO obb-fx-fill $(echo "$r" | tail -c 300)"
[ "$(echo "$r" | jcode)" = OK ] && pass obb-fx-fill || fail obb-fx-fill "$(echo "$r" | tail -c 300)"
r=$(br press "${B:-2}"); echo "INFO obb-fx-press-asks $(echo "$r" | tail -c 300)"
tok=$(echo "$r" | wj 'd.get("confirm") or ""' 2>/dev/null)
[ "$(echo "$r" | jcode)" = CONFIRM_REQUIRED ] && [ -n "$tok" ] && pass obb-fx-press-asks-first || fail obb-fx-press-asks-first "$(echo "$r" | tail -c 200)"
r=$(br press "${B:-2}" --confirm "$tok"); echo "INFO obb-fx-press $(echo "$r" | tail -c 300)"
[ "$(echo "$r" | jcode)" = OK ] && brwait "SUBMITTED hello-b1" && pass obb-fx-press || fail obb-fx-press "$(echo "$r" | tail -c 200) now: $(brshort)"
r=$(br tabs); echo "INFO obb-fx-tabs $(echo "$r" | tail -c 400)"
echo "$r" | grep -q 'form.html' && ! echo "$r" | grep -q 'cog.html' && pass obb-fx-tabs-are-firefoxs || fail obb-fx-tabs-are-firefoxs "$(echo "$r" | tail -c 300)"
r=$(br open http://127.0.0.1:8765/two.html); echo "INFO obb-fx-open-new $(echo "$r" | tail -c 200)"
brwait OBB-TWO-PAGE && pass obb-fx-open-new-tab || fail obb-fx-open-new-tab "$(brshort)"
echo "INFO obb-fx-tabs-after-new $(br tabs | tail -c 500)"
# (which window each tab is in, which is active, which window Firefox counts as focused; and sway's windows)
obb fxtabs; obb sway after-new-tab; echo "INFO obb-focused-after-new $(obb focused)"
L2=$(lines $LINKLOG); H2=$(lines $HOSTLOG)
[ "$(br tabs | wj 'len(d["data"]["tabs"])')" = 2 ] && pass obb-fx-two-tabs || fail obb-fx-two-tabs "$(br tabs | tail -c 300)"
# the same tab goes on: the page's link followed (the browser's own navigation)
N1=$(obb item $OBB/read.json "to the form")
# (past the person's own grant, browser_link.py PERSON_LIFE 60 s: the reader is taken out and put back, and the
# numbers of the read above still name this page; without KVM the minute passed by itself and the follow answered
# NO_SUCH_ITEM, 29 Dec 2026)
sleep 65
r=$(br follow "${N1:-1}"); echo "INFO obb-fx-go $(echo "$r" | tail -c 200)"
brwait OBB-MARKER-7731 && [ "$(br tabs | wj 'len(d["data"]["tabs"])')" = 2 ] && pass obb-fx-go || fail obb-fx-go "$(brshort)"
r=$(br back); echo "INFO obb-fx-back $(echo "$r" | tail -c 200)"
brwait OBB-TWO-PAGE && pass obb-fx-back || fail obb-fx-back "$(brshort)"
echo "INFO obb-fx-nav-link $(since $LINKLOG $L2 | tail -25 | cut -c1-200 | tr '\n' ' ')"
echo "INFO obb-fx-nav-host $(since $HOSTLOG $H2 | tail -10 | cut -c1-200 | tr '\n' ' ')"
echo "INFO obb-fx-tabs-after-nav $(br tabs | tail -c 500)"
# (7) back with no history in this tab (it was opened with two.html): the page on show stays.
# (Firefox's tabs.goBack does nothing there and refuses nothing, so the extension never says NO_HISTORY and the
# application waits for a page that does not come: on a slow computer its answer is PAGE_NOT_READY, and then the
# read must show the same page)
t0=$(date +%s); r=$(br back); echo "INFO obb-fx-back-no-history $(( $(date +%s) - t0 ))s $(echo "$r" | tail -c 300)"
if echo "$r" | grep -q "OBB-TWO-PAGE"; then pass obb-fx-back-no-history
elif [ "$(echo "$r" | jcode)" = PAGE_NOT_READY ] && brwait OBB-TWO-PAGE; then pass obb-fx-back-no-history
else fail obb-fx-back-no-history "$(echo "$r" | tail -c 300) now: $(brshort)"; fi
since $HOSTLOG $H0 | grep -c '"bad_frame"\|"encoding"' | sed 's/^/INFO obb-host-bad-frames-so-far /'
# (6) tabs switch: does Firefox raise its own window under sway? The focus is put on a window that is no browser
# first (the person's terminal or chat; "looked at last" stays Firefox)
swaymsg '[app_id="^(?!osyr-browser$|falken-browser).*"] focus' >/dev/null 2>&1; sleep 2
before=$(obb focused)
r=$(bry tabs --switch 1); after=$(obb focused)
echo "INFO obb-fx-switch focus before [$before] after [$after]: $(echo "$r" | tail -c 200)"
[ "$(echo "$r" | jcode)" = OK ] && [ "$(br tabs | wj '[t["current"] for t in d["data"]["tabs"]]')" = "[True, False]" ] && pass obb-fx-switch || fail obb-fx-switch "$(br tabs | tail -c 300)"
r=$(bry tabs --close 2); echo "INFO obb-fx-close $(echo "$r" | tail -c 200)"
[ "$(br tabs | wj 'len(d["data"]["tabs"])')" = 1 ] && pass obb-fx-close || fail obb-fx-close "$(br tabs | tail -c 300)"
# the numbers of a read of one browser's page are refused on the other; and the browser looked at last no longer
# chooses: with cog's window in front the tools still work on OSYR Browser
fxfocus; brwait OBB-MARKER-7731 >/dev/null
r=$(OSYR_BROWSER_KEEP=cog br fill 1 x); echo "INFO obb-cross-fx-to-cog $(echo "$r" | tail -c 300)"
case $(echo "$r" | jcode) in OK|CONFIRM_REQUIRED) fail obb-cross-fx-read-refused-on-cog "$(echo "$r" | tail -c 300)" ;;
    *) pass obb-cross-fx-read-refused-on-cog ;; esac
OSYR_BROWSER_KEEP=cog brwait OBB-COG-PAGE >/dev/null
r=$(br press 1); echo "INFO obb-cross-cog-to-fx $(echo "$r" | tail -c 300)"
case $(echo "$r" | jcode) in OK|CONFIRM_REQUIRED) fail obb-cross-cog-read-refused-on-fx "$(echo "$r" | tail -c 300)" ;;
    *) pass obb-cross-cog-read-refused-on-fx ;; esac
cogfocus; echo "INFO obb-focused $(obb focused)"
brwait OBB-MARKER-7731 && pass obb-cog-in-front-tools-on-browser || fail obb-cog-in-front-tools-on-browser "$(brshort)"
OSYR_BROWSER_KEEP=cog br tabs --close 1 >/dev/null
fxfocus
# (8) a lone surrogate in a page's title
r=$(br open http://127.0.0.1:8765/sur.html); brwait OBB-SUR-PAGE >/dev/null
H2=$(lines $HOSTLOG); sleep 2
r=$(br tabs); echo "INFO obb-sur-tabs $(echo "$r" | tail -c 300)"
python3 -c 'import json,sys; d=json.loads(sys.argv[1]); t=[x for x in d["data"]["tabs"] if "B half" in json.dumps(x, ensure_ascii=False)]; print(t); sys.exit(0 if t and "�" in json.dumps(t, ensure_ascii=False) else 1)' "$r" \
    && pass obb-lone-surrogate-replaced || fail obb-lone-surrogate-replaced "$(echo "$r" | tail -c 300) host: $(since $HOSTLOG $H2 | tr '\n' ' ')"
bry tabs --close 2 >/dev/null
# the background stays (Manifest V2, persistent) with nothing asked for 100 s
HP=$(pgrep -u "$(id -u)" -f -- '-IB /usr/lib/falken/apps/browser/falken-browser-host' | head -1); H3=$(lines $HOSTLOG)
sleep 100
HP2=$(pgrep -u "$(id -u)" -f -- '-IB /usr/lib/falken/apps/browser/falken-browser-host' | head -1)
[ -n "$HP" ] && [ "$HP" = "$HP2" ] && ! since $HOSTLOG $H3 | grep -q '"end"' && pass obb-background-stays-100s \
    || fail obb-background-stays-100s "host $HP then $HP2; $(since $HOSTLOG $H3 | tr '\n' ' ')"
fxfocus; brwait OBB-MARKER-7731 && pass obb-fx-read-after-idle || { fail obb-fx-read-after-idle "$(brshort)"; obb host 1
    echo "INFO obb-idle-tabs $(br tabs | tail -c 500)"; echo "INFO obb-idle-link $(since $LINKLOG $L2 | tail -15 | cut -c1-200 | tr '\n' ' ')"; }
# impostors: the real host file with the right arguments started by a program of the person's; a program that
# connects to engine.sock itself
L2=$(lines $LINKLOG)
obb impostor-host; sleep 2
since $LINKLOG $L2 | sed 's/^/INFO obb-link-log-impostor-host /'
since $LINKLOG $L2 | grep -q '"engine_refused", "why": "parent' && pass obb-impostor-host-refused \
    || fail obb-impostor-host-refused "$(since $LINKLOG $L2 | tr '\n' ' ')"
L3=$(lines $LINKLOG)
obb impostor-sock; sleep 1
since $LINKLOG $L3 | grep -q '"engine_refused"' && ! since $LINKLOG $L3 | grep -q engine_linked && pass obb-impostor-sock-refused || fail obb-impostor-sock-refused "$(since $LINKLOG $L3 | tr '\n' ' ')"
obb host 10 >/dev/null && pass obb-real-host-kept || fail obb-real-host-kept "the real host is gone"
since $HOSTLOG $H0 | sort | uniq -c | sed 's/^/INFO obb-host-log-on /' | head -20
ss -ltnpH 2>/dev/null | grep -q '"osyr-browser' && fail obb-no-listening-port "$(ss -ltnpH | grep osyr-browser)" || pass obb-no-listening-port
ffstop after-launcher
# --- 5. A program of the person's starting the real Firefox (the stub, as the launcher does) on the real profile with
# --marionette: the link refuses its host for that switch alone
L5=$(lines $LINKLOG)
env -i HOME="$HOME" USER="$USER" LOGNAME="$USER" LANG="${LANG:-C.UTF-8}" PATH=/usr/bin:/bin XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" \
    WAYLAND_DISPLAY="$WAYLAND_DISPLAY" MOZ_ENABLE_WAYLAND=1 MOZ_CRASHREPORTER_DISABLE=1 \
    "$PROG" --no-remote --profile "$PROF" --name osyr-browser --class osyr-browser --marionette >> $OBB/marionette.log 2>&1 &
MPID=$!
obb watchhost 300 "$MPID" > $OBB/watch3.txt 2>&1; sed 's/^INFO obb-host-seen/INFO obb-host-seen-marionette/' $OBB/watch3.txt
obb link
i=0; while [ $i -lt 40 ] && ! since $LINKLOG $L5 | grep -q 'engine_linked\|engine_refused'; do sleep 2; i=$((i + 1)); done
since $LINKLOG $L5 | sort | uniq -c | sed 's/^/INFO obb-link-log-marionette /' | head -5
since $LINKLOG $L5 | grep -q '"why": "parent_arguments"' && ! since $LINKLOG $L5 | grep -q engine_linked \
    && pass obb-marionette-parent-refused || fail obb-marionette-parent-refused "$(since $LINKLOG $L5 | tail -3 | tr '\n' ' ')"
ffstop after-marionette
# --- 5b. Step B6: the vault fills the Firefox page on show (docs/OTHER-BROWSER-PHASE-B.md 11, "To verify in the VM
# (B6)"). A test vault in its own folder (XDG_DATA_HOME for the vault's commands only), one invented entry for the
# local sign-in page; the person's key in the vault's window is a stand-in (OSYR_TEST_PASSWORDS_PROMPT, as in
# [browser-clientcert]) that presses the first letter and may first change the screen (the file "between"). The marker
# password is made here and written only into the test pages' folder; every other place is searched for it.
B6=/tmp/obb-b6; rm -rf $B6; mkdir -p $B6/share $B6/www; chmod 700 $B6
B6M="Qz8w-$(head -c 16 /dev/urandom | sha256sum | cut -c1-12)-pw"     # the invented password (hex: no word in it)
B6MASTER="vm b6 master password 7"
# (the vault's command, its time limit first, without the console as its terminal)
b6pv() { b6t=$1; shift; timeout -k 5 "$b6t" setsid -w env XDG_DATA_HOME=$B6/share osyr passwords "$@" --json </dev/null > $B6/pv.out 2>&1; tail -n 1 $B6/pv.out; }
b6fill() { echo "INFO obb-b6-step fill $(date +%T)" >&2; b6pv 150 fill; }
# (a terminal for the commands that ask the person: the answers in B6PAIRS, never in argv; each answer only after its
# own prompt, which comes after the previous answer; at most 120 s)
b6tty() { python3 -I - "$@" <<'PYEOF'
import json, os, pty, select, signal, sys, time
pairs, argv = json.loads(os.environ.pop("B6PAIRS")), sys.argv[1:]
pid, fd = pty.fork()
if pid == 0:
    os.execvp(argv[0], argv)
out, mark, end, done = b"", 0, time.time() + 120, False
while time.time() < end:
    if not select.select([fd], [], [], 1)[0]:
        if os.waitpid(pid, os.WNOHANG)[0]:
            done = True
            break
        continue
    try:
        b = os.read(fd, 1024)
    except OSError:
        break
    if not b:
        break
    out += b
    if pairs and pairs[0][0].encode() in out[mark:]:
        time.sleep(0.2); os.write(fd, pairs.pop(0)[1].encode() + b"\n"); mark = len(out)
if not done:
    if time.time() >= end:
        out += b"\nB6TTY-TIMEOUT\n"
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        os.waitpid(pid, 0)
    except OSError:
        pass
sys.stdout.write(out.decode(errors="replace"))
PYEOF
}
cat > $B6/prompt.py <<'PYEOF'
import json, os, socket, subprocess, sys
path, record, between = sys.argv[1], sys.argv[2], sys.argv[3]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.connect(path); f = s.makefile("rwb")
f.write(json.dumps({"token": os.environ["OSYR_VAULT_PROMPT_TOKEN"]}).encode() + b"\n"); f.flush()
q = json.loads(f.readline()); open(record, "a").write(json.dumps(q) + "\n")
if os.path.exists(between):
    cmd = open(between).read().strip(); os.unlink(between)
    subprocess.run(["sh", "-c", cmd], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
f.write(json.dumps({"key": q["choices"][0]["key"] if q.get("choices") else None}).encode() + b"\n"); f.flush()
PYEOF
# the sign-in page: it says whether its fields hold what the vault wrote (FILLED-RIGHT), and copies the password into a
# text field and its own text, as some pages do (the reads must hide them); keep.html throws away values not typed
cat > $B6/www/login.tpl <<'HTMLEOF'
<!doctype html><html><head><meta charset="utf-8"><title>B6 sign in</title></head><body>
<h1>B6-LOGIN-PAGE</h1><form onsubmit="return false">
<label for="u">Email</label> <input id="u" name="email" type="email" autocomplete="username">
<label for="p">Password</label> <input id="p" name="password" type="password" autocomplete="current-password">
<label for="s">Shown</label> <input id="s" name="shown" type="text">
<button type="submit">Sign in</button></form><p id="st">STATUS EMPTY</p><p id="cp">You typed nothing</p>
<script>
const W = "@MARK@", u = document.getElementById("u"), p = document.getElementById("p");
setInterval(() => {
  document.getElementById("st").textContent = "STATUS " + (p.value === W && u.value === "ana@example.org" ? "FILLED-RIGHT" : p.value ? "OTHER" : "EMPTY");
  document.getElementById("s").value = p.value; document.getElementById("cp").textContent = "You typed " + p.value;
}, 300);
@EXTRA@
</script></body></html>
HTMLEOF
python3 -I - "$B6M" $B6/www <<'PYEOF'
import sys
mark, d = sys.argv[1], sys.argv[2]
t = open(d + "/login.tpl").read().replace("@MARK@", mark)
open(d + "/login.html", "w").write(t.replace("@EXTRA@", ""))
open(d + "/keep.html", "w").write(t.replace("B6-LOGIN-PAGE", "B6-KEEP-PAGE").replace("@EXTRA@",
    'for (const e of [u, p]) e.addEventListener("change", ev => { if (!ev.isTrusted) setTimeout(() => { e.value = ""; }, 0); });'))
PYEOF
rm -f $B6/www/login.tpl
printf '<!doctype html><html><head><meta charset="utf-8"><title>B6 other</title></head><body><p>B6-OTHER-PAGE</p></body></html>\n' > $B6/www/other.html
python3 -m http.server 8767 --bind 127.0.0.1 --directory $B6/www >/dev/null 2>&1 & B6W1=$!
python3 -m http.server 8768 --bind 127.0.0.1 --directory $B6/www >/dev/null 2>&1 & B6W2=$!
B6L=http://127.0.0.1:8767/login.html
# the vault: locked first (another test's), then made here with one entry, then unlocked with the stand-in window
b6pv 30 lock >/dev/null
r=$(B6PAIRS="[[\"Password for\", \"$B6M\"], [\"The same again\", \"$B6M\"], [\"New master password\", \"$B6MASTER\"], [\"The same again\", \"$B6MASTER\"]]" \
    b6tty env XDG_DATA_HOME=$B6/share osyr passwords add 127.0.0.1:8767 --user ana@example.org --url $B6L)
echo "INFO obb-b6-add $(echo "$r" | tail -c 200 | tr '\n\r' '  ')"
b6pv 30 lock >/dev/null
# (without KVM these fills are minutes apart and the vault's own lock, ten minutes without use, closed it between two
# of them, 29 Dec 2026: a long one for this section)
r=$(OSYR_TEST_PASSWORDS_LOCK_SECONDS=36000 OSYR_TEST_PASSWORDS_PROMPT="[\"python3\", \"-I\", \"$B6/prompt.py\", \"{sock}\", \"$B6/asked.jsonl\", \"$B6/between\"]" \
    B6PAIRS="[[\"Master password\", \"$B6MASTER\"]]" b6tty env XDG_DATA_HOME=$B6/share osyr passwords unlock)
[ "$(b6pv 30 list | jcode)" = OK ] && grep -q ana@example.org $B6/pv.out && pass obb-b6-vault-ready || fail obb-b6-vault-ready "$(echo "$r" | tail -c 200) $(tail -c 200 $B6/pv.out)"
# Firefox again, on the sign-in page
/usr/lib/osyr/osyr-other-browser $B6L; obb host 120 >/dev/null
fxfocus; brwait B6-LOGIN-PAGE >/dev/null || echo "INFO obb-b6-page-not-read $(brshort)"
# 1. The happy path: filled, both fields hold it, never submitted; the window was asked with the page's origin
L6=$(lines $LINKLOG)
r=$(b6fill); echo "INFO obb-b6-fill $(echo "$r" | tail -c 300)"
[ "$(echo "$r" | jcode)" = OK ] && [ "$(echo "$r" | wj 'd["data"].get("user_filled")')" = True ] && pass obb-b6-fill \
    || fail obb-b6-fill "$(echo "$r" | tail -c 300) link: $(since $LINKLOG $L6 | tail -5 | tr '\n' ' ')"
grep -q '"site": "http://127.0.0.1:8767"' $B6/asked.jsonl && pass obb-b6-asked-site || fail obb-b6-asked-site "$(tail -c 300 $B6/asked.jsonl 2>&1)"
fxfocus; brwait FILLED-RIGHT && pass obb-b6-fields-hold || fail obb-b6-fields-hold "$(brshort)"
grep -q '\[hidden\]' $OBB/read.json && ! grep -qF -- "$B6M" $OBB/read.json && pass obb-b6-read-masked || fail obb-b6-read-masked "$(brshort)"
br find typed > $B6/find.json; br tabs > $B6/tabs.json
! grep -qiF -- "$B6M" $OBB/read.json $B6/find.json $B6/tabs.json $B6/pv.out && pass obb-b6-no-marker-in-answers \
    || fail obb-b6-no-marker-in-answers "the marker in a tool's answer"
# 2. /look while the filled site is on show, and on another site (Firefox's part of the screen guard: M2)
b6look() { python3 -c 'import sys; sys.path.insert(0, "/usr/lib/osyr"); from osyr.passwords import onscreen; print(onscreen.firefox_exposed(), onscreen.reason())' 2>&1 | tail -1; }
r=$(b6look); echo "INFO obb-b6-look-filled $r"
[ "${r%% *}" = True ] && pass obb-b6-look-refused-on-filled-site || fail obb-b6-look-refused-on-filled-site "$r"
br open http://127.0.0.1:8768/other.html >/dev/null; brwait B6-OTHER-PAGE >/dev/null
r=$(b6look); echo "INFO obb-b6-look-other $r (the second word: also cog's part, a cog tab may run)"
[ "${r%% *}" = False ] && pass obb-b6-look-allowed-other-site || fail obb-b6-look-allowed-other-site "$r"
# 3. Another site (another port: another origin): no entry of exactly it
bropen http://127.0.0.1:8768/login.html; brwait B6-LOGIN-PAGE >/dev/null
r=$(b6fill); echo "INFO obb-b6-other-origin $(echo "$r" | tail -c 200)"
[ "$(echo "$r" | jcode)" = NO_ENTRY_FOR_SITE ] && fxfocus && brwait 'STATUS EMPTY' >/dev/null && pass obb-b6-other-origin-refused \
    || fail obb-b6-other-origin-refused "$(echo "$r" | tail -c 200) $(brshort)"
# 4. Another tab put in front between the person's choice and the fill
# (the other tab is made first and put in front by a key: the window the person answers in has 60 s, the vault's
# PROMPT_WAIT, and opening a tab from here took longer without KVM, so the vault said CANCELLED, 29 Dec 2026)
bropen $B6L; br open http://127.0.0.1:8767/other.html >/dev/null; brwait B6-OTHER-PAGE >/dev/null
bry tabs --switch 1 >/dev/null; fxfocus; brwait 'STATUS EMPTY' >/dev/null
echo "swaymsg '[app_id=\"^osyr-browser\$\"] focus'; wtype -M ctrl -k Next -m ctrl; sleep 5" > $B6/between
r=$(b6fill); echo "INFO obb-b6-tab-changed $(echo "$r" | tail -c 200)"
c=$(echo "$r" | jcode)
bry tabs --switch 1 >/dev/null; fxfocus; brwait B6-LOGIN-PAGE >/dev/null
[ "$c" = NOT_FILLED ] && grep -q 'STATUS EMPTY' $OBB/read.json && pass obb-b6-tab-changed-refused || fail obb-b6-tab-changed-refused "$c $(brshort)"
bry tabs --close 2 >/dev/null
# 5. A private window in front (Ctrl+Shift+P): refused with its notice, nothing in the tab behind, no current tab
br reload >/dev/null; brwait 'STATUS EMPTY' >/dev/null
fxfocus; timeout 10 wtype -M ctrl -M shift -k p -m shift -m ctrl; sleep 8
echo "INFO obb-b6-private-focused $(obb focused)"
# (a browser busy opening its window, without KVM, does not answer the list in its 5 s: asked until it does)
i=0; while obb fxtabs > $B6/fxtabs.txt 2>&1; cat $B6/fxtabs.txt; ! grep -q '"ok": true' $B6/fxtabs.txt && [ $i -lt 8 ]; do
    sleep 5; i=$((i + 1)); done
grep -q '"current": null' $B6/fxtabs.txt && pass obb-b6-private-no-current || fail obb-b6-private-no-current "$(tail -c 300 $B6/fxtabs.txt)"
r=$(b6fill); echo "INFO obb-b6-private $(echo "$r" | tail -c 300)"
[ "$(echo "$r" | jcode)" = OTHER_BROWSER ] && echo "$r" | grep -q "private window" && pass obb-b6-private-refused \
    || fail obb-b6-private-refused "$(echo "$r" | tail -c 300)"
r=$(br read); [ "$(echo "$r" | jcode)" = OTHER_BROWSER_NO_PAGE ] && pass obb-b6-private-tools-no-page || fail obb-b6-private-tools-no-page "$(echo "$r" | tail -c 300)"
timeout 10 wtype -M ctrl -M shift -k w -m shift -m ctrl; sleep 5
fxfocus; brwait B6-LOGIN-PAGE >/dev/null
grep -q 'STATUS EMPTY' $OBB/read.json && pass obb-b6-private-tab-behind-untouched || fail obb-b6-private-tab-behind-untouched "$(brshort)"
# 6. A page that throws away a value it did not see typed: NOT_KEPT, in the person's words
bropen http://127.0.0.1:8767/keep.html; brwait B6-KEEP-PAGE >/dev/null
r=$(b6fill); echo "INFO obb-b6-not-kept $(echo "$r" | tail -c 300)"
[ "$(echo "$r" | jcode)" = NOT_KEPT ] && echo "$r" | grep -q "only accepts typing" && pass obb-b6-not-kept || fail obb-b6-not-kept "$(echo "$r" | tail -c 300)"
# 8. cog in front (a tab of its own entry points on the sign-in page): the fill goes to cog, as before; Firefox's page
# is not touched
bropen $B6L; fxfocus; brwait 'STATUS EMPTY' >/dev/null
OSYR_BROWSER_KEEP=cog br open $B6L >/dev/null; cogfocus
OSYR_BROWSER_KEEP=cog brwait B6-LOGIN-PAGE >/dev/null || echo "INFO obb-b6-cog-page $(brshort)"
cogfocus; echo "INFO obb-b6-cog-focused $(obb focused)"
r=$(b6fill); echo "INFO obb-b6-cog $(echo "$r" | tail -c 300)"
cogfocus; OSYR_BROWSER_KEEP=cog brwait FILLED-RIGHT && [ "$(echo "$r" | jcode)" = OK ] && pass obb-b6-cog-in-front-fills-cog || fail obb-b6-cog-in-front-fills-cog "$(echo "$r" | tail -c 200) $(brshort)"
fxfocus; brwait B6-LOGIN-PAGE >/dev/null; grep -q 'STATUS EMPTY' $OBB/read.json && pass obb-b6-cog-in-front-firefox-untouched \
    || fail obb-b6-cog-in-front-firefox-untouched "$(brshort)"
OSYR_BROWSER_KEEP=cog br tabs --close 1 >/dev/null
# 9. No link running (the assistant not used since login): the vault starts it, Firefox's host links again, it fills
br reload >/dev/null; brwait 'STATUS EMPTY' >/dev/null
for p in $(pgrep -u "$(id -u)" -f -- '-I -B /usr/lib/falken/apps/browser/browser_link.py'); do kill "$p"; done; sleep 2
pgrep -u "$(id -u)" -f -- '-I -B /usr/lib/falken/apps/browser/browser_link.py' >/dev/null && echo "INFO obb-b6-link-still-there"
fxfocus; r=$(b6fill); echo "INFO obb-b6-link-start $(echo "$r" | tail -c 300)"
c=$(echo "$r" | jcode)
# (without KVM the reader put into the page can take longer to answer than the extension and the vault wait: "not
# ready yet", and the person presses the key again. The link the vault started must be the one running)
if [ "$c" = PAGE_NOT_READY ] && pgrep -u "$(id -u)" -f -- '-I -B /usr/lib/falken/apps/browser/browser_link.py' >/dev/null; then
    sleep 10; fxfocus; r=$(b6fill); echo "INFO obb-b6-link-start-again $(echo "$r" | tail -c 300)"; c=$(echo "$r" | jcode)
fi
if [ "$c" = OK ]; then pass obb-b6-link-started-by-vault
elif [ "$c" = OTHER_BROWSER ] && echo "$r" | grep -q "not connected"; then
    echo "INFO obb-b6-link-started-by-vault: the host took longer than the vault's 5 s (slow VM without KVM): measure on the laptop"
else fail obb-b6-link-started-by-vault "$(echo "$r" | tail -c 300)"; fi
# what cannot be driven here
echo "INFO obb-b6-not-driven: a page in a frame, a site's sign-in popup, React (no network), MAYBE_FILLED (a page that hangs in its handler), the real Super+P window and its notices: native tests (tests/otherbrowser_*_cases.py) and the laptop"
# the marker in no file but the test pages' and Firefox's own (its session files may keep the copy the page made: the
# accepted risk, SECURITY.md)
b6pv 30 lock >/dev/null
B6PAIRS='[]' b6tty env XDG_DATA_HOME=$B6/share osyr passwords forget-fills --yes >/dev/null
hits=$(grep -D skip -rlF -- "$B6M" "$HOME/.local/state" "$HOME/.cache" "$XDG_RUNTIME_DIR" /tmp/obb $B6/share $B6/pv.out $B6/asked.jsonl 2>/dev/null | head -5)
[ -z "$hits" ] && pass obb-b6-no-marker-in-logs || fail obb-b6-no-marker-in-logs "$hits"
echo "INFO obb-b6-profile-files-with-marker $(grep -D skip -rlF -- "$B6M" "$PROF" 2>/dev/null | wc -l)"
kill $B6W1 $B6W2 2>/dev/null
rm -rf $B6
ffstop after-b6
kill $WWW 2>/dev/null
rm -f "$PROF/user.js"; sed -i '/"browser.startup.page"/d' "$PROF/prefs.js" 2>/dev/null
else
fail obb-engine-installed "$(ls -l $PROG 2>&1)"
fi
fi

# --- [diagrams-editor] The Diagrams editor in OSYR Browser, under its Landlock domain (docs/FIREFOX-MAIN-PLAN.md, 4a) -----
# Written without a VM (28 Dec 2026): NOT RUN YET. It needs the browser in the image and a screen.
export SWAYSOCK=$(ls -t /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
if [ -x /usr/lib/osyr-browser/osyr-browser ] && [ -n "$SWAYSOCK" ]; then
    DES="$XDG_RUNTIME_DIR/falken/diagrams-editor"
    deget() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2]))' "$DES/editor.json" "$1" 2>/dev/null; }
    dewait() { i=0; while [ $i -lt 90 ] && [ "$(deget phase)" != "$1" ]; do sleep 2; i=$((i + 1)); done; [ "$(deget phase)" = "$1" ]; }
    derun() {   # $1: a tag; opens, checks, changes, saves and closes
        osyr diagrams delete "vm edit $1" --json >/dev/null 2>&1
        osyr diagrams new "VM edit $1" --description "A -> B" --json >/dev/null
        : > /tmp/diaged-tcp; : > /tmp/diaged-udp
        ( while :; do ss -Htanp >> /tmp/diaged-tcp; ss -Huanp >> /tmp/diaged-udp; sleep 0.1; done ) 2>/dev/null &
        sampler=$!
        r=$(osyr diagrams edit "vm edit $1" --json | jcode); [ "$r" = OK ] && dewait open && pass "diaged-$1-shows-the-diagram" \
            || fail "diaged-$1-shows-the-diagram" "$r $(cat "$DES/editor.json" 2>&1 | head -c 200) $(tail -n 3 "$HOME/.local/state/falken/diagrams-engine.err" 2>&1 | head -c 300)"
        app=$(deget app_id); pid=$(deget engine)
        w=$(swaymsg -r -t get_tree | python3 -c 'import json,sys
s=[json.load(sys.stdin)]
while s:
    n=s.pop(); s+=n.get("nodes",[])+n.get("floating_nodes",[])
    if str(n.get("app_id")).startswith(("falken-diagrams-editor","osyr-browser")) and n.get("pid"): print(n.get("app_id"), n.get("pid"))')
        echo "$w" | grep -qx "$app $pid" && pass "diaged-$1-own-window-name" || fail "diaged-$1-own-window-name" "want $app $pid: $w"
        tr '\0' ' ' < "/proc/$pid/cmdline" | grep -q -- "--profile $DES/profile-.* --no-remote --new-instance" \
            && [ "$(deget engine_net_confined)" = True ] && pass "diaged-$1-throw-away-and-confined" \
            || fail "diaged-$1-throw-away-and-confined" "$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>&1 | head -c 300) net=$(deget engine_net_confined)"
        # (all descendants: content processes are the fork server's children, not the browser's)
        detree() { for c in $(pgrep -P "$1"); do echo "$c"; detree "$c"; done; }
        kids=$(detree "$pid"); sb=0
        for k in $kids; do grep -q '^Seccomp:[[:space:]]*2' "/proc/$k/status" 2>/dev/null \
            && [ "$(readlink "/proc/$k/ns/user")" != "$(readlink /proc/self/ns/user)" ] && sb=$((sb + 1)); done
        [ "$sb" -ge 1 ] && pass "diaged-$1-browser-sandbox-runs" || fail "diaged-$1-browser-sandbox-runs" "children: $(echo $kids), sandboxed: $sb"
        hosts=; pgrep -f falken-browser-host >/dev/null && hosts=$(for h in $(pgrep -f falken-browser-host); do ps -o ppid= -p "$h" | tr -d ' '; done)
        echo "$hosts" | grep -qxE "$(echo $pid $kids | tr ' ' '|')" && fail "diaged-$1-no-extension-host" "a host of the editor's browser runs" \
            || pass "diaged-$1-no-extension-host"
        port=$(grep -h 'network.proxy.http_port' "$DES"/profile-*/browser/user.js | grep -o '[0-9]*);' | tr -dc 0-9)
        # (the helper closes each connection after its answer: looked at from the sampler, started before the editor)
        kill "$sampler" 2>/dev/null; wait "$sampler" 2>/dev/null
        pids="pid=($(echo $pid $kids | tr ' ' '|')),"
        mine=$(grep -E "$pids" /tmp/diaged-tcp)
        [ -s /tmp/diaged-tcp ] && echo "$mine" | awk -v p="127.0.0.1:$port" '$5 == p {ok=1} END {exit !ok}' \
            && other=$(echo "$mine" | awk -v p="127.0.0.1:$port" '$5 != p') && ulp=$(grep -E "$pids" /tmp/diaged-udp; true) \
            && [ -z "$other$ulp" ] && pass "diaged-$1-talks-to-the-helper-only" \
            || fail "diaged-$1-talks-to-the-helper-only" "port $port, lines $(wc -l < /tmp/diaged-tcp): $(echo "$mine" | head -n 5 | tr '\n' ' ') $(grep -E "$pids" /tmp/diaged-udp | head -n 3 | tr '\n' ' ')"
        swaymsg "[app_id=\"$app\"] focus" >/dev/null; sleep 5
        wtype -M ctrl -k a -m ctrl; sleep 1; wtype -k Right -k Right -k Right; sleep 2; wtype -M ctrl -k s -m ctrl; sleep 5
        i=0; while [ $i -lt 30 ] && ! [ "$(deget saves)" -ge 1 ] 2>/dev/null; do sleep 2; i=$((i + 1)); done
        [ "$(deget saves)" -ge 1 ] 2>/dev/null && pass "diaged-$1-saves" || fail "diaged-$1-saves" "saves=$(deget saves) $(tail -n 3 "$HOME/.local/state/falken/diagrams-editor.err" 2>&1 | head -c 300)"
        swaymsg "[app_id=\"$app\"] kill" >/dev/null; dewait closed; sleep 8
        [ -z "$(ls -d "$DES"/profile-* 2>/dev/null)" ] && ! pgrep -f "$DES/profile-" >/dev/null && pass "diaged-$1-nothing-left" \
            || fail "diaged-$1-nothing-left" "$(ls -d "$DES"/profile-* 2>&1) $(pgrep -af "$DES/profile-" | head -c 200)"
    }
    /usr/lib/osyr/osyr-other-browser --quit >/dev/null 2>&1
    derun alone
    /usr/lib/osyr/osyr-other-browser >/dev/null 2>&1; sleep 30
    person=$(pgrep -u "$(id -u)" -o -f '^/usr/lib/osyr-browser/osyr-browser(-bin)? --no-remote --profile .*/other-browser/profile')
    derun with-the-browser-open
    [ -n "$person" ] && kill -0 "$person" 2>/dev/null && pass diaged-person-browser-untouched || fail diaged-person-browser-untouched "pid $person"
    /usr/lib/osyr/osyr-other-browser --quit >/dev/null 2>&1
    swaymsg workspace number 1 >/dev/null
fi

# --- [session-restore] The windows of the last session open again at login (osyr ui restore; docs/ARCHITECTURE.md) ----
# Written without a VM (25 Dec 2026): NOT RUN YET. Near the end because it ends the desktop: a terminal in a folder and a
# Notes window, each on its desktop; then a log-out as osyr-logout does it (its marker, then `swaymsg exit`), the
# automatic login of the USB stick, and both are looked for in the new sway's tree.
export SWAYSOCK=$(ls -t /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1) WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-1}
sr_where() {   # prints "terminal-folder@desktop" and "view@desktop" of every foot window, in the tree's order
    swaymsg -r -t get_tree | python3 -c '
import json, os, sys
sys.path.insert(0, "/usr/lib/osyr")
from osyr import restore
for w in restore.snapshot(json.load(sys.stdin)) or []:
    print((w["open"].get("folder") or w["open"].get("app", "?")) + "@" + w["workspace"])'
}
sr_has() {   # sr_has <word> <tries>: waits (1 s each) until the line is in sr_where
    for i in $(seq 1 "$2"); do sr_where 2>/dev/null | grep -qxF "$1" && return 0; sleep 1; done
    return 1
}
pgrep -u "$(id -u)" -f 'ui restore watch' >/dev/null && pass restore-service || fail restore-service "the session's watcher is not running"
[ "$(osyr ui restore on --json | jcode)" = OK ] && pass restore-on || fail restore-on "$(osyr ui restore on --json)"
sr_dir=$HOME/restore-check; mkdir -p "$sr_dir"
osyr notes create "Restore check" --text "- one" --json >/dev/null
swaymsg 'workspace number 7' >/dev/null
swaymsg "exec cd $sr_dir && osyr-term" >/dev/null
sr_has "$sr_dir@7" 60 && pass restore-terminal-seen || fail restore-terminal-seen "$(sr_where | tr '\n' ' ')"
swaymsg 'workspace number 8' >/dev/null
osyr notes show "Restore check" --json >/dev/null
sr_has "notes@8" 60 && pass restore-view-seen || fail restore-view-seen "$(sr_where | tr '\n' ' ')"
swaymsg 'workspace number 1' >/dev/null
sr_f=$HOME/.local/state/osyr/session.json
for i in $(seq 1 45); do grep -q '"workspace": "8"' "$sr_f" 2>/dev/null && break; sleep 1; done
[ "$(stat -c %a "$sr_f" 2>/dev/null)" = 600 ] && grep -qF "$sr_dir" "$sr_f" && grep -q '"workspace": "8"' "$sr_f" \
    && pass restore-saved || fail restore-saved "$(ls -l "$sr_f" 2>&1) $(head -c 400 "$sr_f" 2>/dev/null)"
sr_old=$SWAYSOCK
mkdir -p "/run/user/$(id -u)/osyr"; : > "/run/user/$(id -u)/osyr/logout"
swaymsg exit >/dev/null 2>&1
for i in $(seq 1 120); do
    SWAYSOCK=$(ls -t /run/user/$(id -u)/sway-ipc.*.sock 2>/dev/null | head -1)
    [ -n "$SWAYSOCK" ] && [ "$SWAYSOCK" != "$sr_old" ] && swaymsg -t get_version >/dev/null 2>&1 && break
    sleep 1
done
export SWAYSOCK
if [ -n "$SWAYSOCK" ] && [ "$SWAYSOCK" != "$sr_old" ]; then
    pass restore-new-session
    sr_has "$sr_dir@7" 120 && pass restore-terminal-back || fail restore-terminal-back "$(sr_where | tr '\n' ' ') $(grep 'ui restore' "$HOME/.local/state/osyr/tools.log" | tail -4 | tr '\n' ' ')"
    sr_has "notes@8" 120 && pass restore-view-back || fail restore-view-back "$(sr_where | tr '\n' ' ') $(grep 'ui restore' "$HOME/.local/state/osyr/tools.log" | tail -4 | tr '\n' ' ')"
    for i in $(seq 1 90); do [ -e "$HOME/.local/state/osyr/session.restoring" ] || break; sleep 1; done
    [ -e "$HOME/.local/state/osyr/session.restoring" ] && fail restore-finished "its marker is still there" || pass restore-finished
else
    fail restore-new-session "no new desktop in 120 s after the log-out"
fi
grep 'ui restore' "$HOME/.local/state/osyr/tools.log" | grep -q "restore-check\|Restore check" && fail restore-log-clean "a folder or a title in the log" || pass restore-log-clean
osyr ui restore forget >/dev/null
# the other browser's kind: accepted in the file
osyr ui restore pause >/dev/null    # (the watcher must not write over the file made here)
( umask 077; printf '%s\n' '{"version": 1, "windows": [{"kind": "browser", "workspace": "3", "open": {}}]}' > "$sr_f" )
[ "$(osyr ui restore status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"]["browser"])')" = 1 ] \
    && pass restore-browser-kind || fail restore-browser-kind "$(osyr ui restore status --json)"
osyr ui restore forget >/dev/null
osyr ui restore resume >/dev/null
rm -rf "$sr_dir"

# --- [multiuser] The installed machine with an encrypted /home and two people (docs/MULTIUSER-PLAN.md) ---------------
# NOT part of the USB-stick run: tests/run.py multiuser() installs on a second disk, adds a second person and runs this
# section over the serial console once as each of them: ROLE=admin (the first person, wheel) and ROLE=other, with
# TAG=admin-/other- on every check name, PW the person's password, OTHER and OTHER_PW the other person's. Checks that
# need the machine as a whole (not once per person) test [ "$ROLE" = admin ]. Packages' checks go in the blocks below
# (named PKG-mu: the plain PKG block is in the section the USB stick runs).
if [ -z "$ROLE" ]; then
    echo "INFO multiuser: only on the installed two-person machine (ONLY=multiuser tests/run.py install)"
else
# The machine is the installed one: /home encrypted, no automatic login, two people, each home theirs and closed to the other
r=$(findmnt -no SOURCE,FSTYPE /home)
[ "$r" = "/dev/mapper/home ext4" ] && grep -qx 'ENCRYPTED=yes' /etc/osyr/install.conf \
    && pass mu-installed-encrypted || fail mu-installed-encrypted "$r"
/usr/lib/osyr/osyr-getty --decide | grep -qx password && pass mu-no-autologin || fail mu-no-autologin "$(/usr/lib/osyr/osyr-getty --decide 2>&1)"
n=$(awk -F: '$3 >= 1000 && $3 < 60000' /etc/passwd | wc -l)
[ "$n" = 2 ] && pass mu-two-people || fail mu-two-people "$n accounts: $(awk -F: '$3 >= 1000 && $3 < 60000 {print $1}' /etc/passwd | tr '\n' ' ')"
id -Gn | tr ' ' '\n' | grep -qx osyr-people && pass mu-in-people-group || fail mu-in-people-group "$(id -Gn)"
if [ "$ROLE" = admin ]; then
    id -Gn | tr ' ' '\n' | grep -qx wheel && pass mu-role-admin || fail mu-role-admin "$(id -Gn)"
else
    id -Gn | tr ' ' '\n' | grep -qx wheel && fail mu-role-ordinary "$ME is in wheel: $(id -Gn)" || pass mu-role-ordinary
fi
loginctl list-sessions --no-legend | awk '{print $3}' | grep -qx "$ME" && pass mu-session-is-mine || fail mu-session-is-mine "$(loginctl list-sessions --no-legend | tr '\n' ' ')"
[ "$(stat -c '%U %a' "$HOME")" = "$ME 700" ] && pass mu-home-mine-0700 || fail mu-home-mine-0700 "$(stat -c '%U %a' "$HOME")"
# (temporary files of this run's own: the other person's run left its fixed /tmp names, which protected_regular keeps
# this person from writing)
mu_err=$(mktemp /tmp/mu-err-XXXXXX)
fscryptctl get_policy "$HOME" >/dev/null 2>"$mu_err" && pass mu-home-encrypted-mine || fail mu-home-encrypted-mine "$(head -c 200 "$mu_err")"
ls "/home/$OTHER" >/dev/null 2>"$mu_err" && fail mu-other-home-closed "listed /home/$OTHER" || pass mu-other-home-closed
rm -f "$mu_err"
# (the folder's own owner and mode need no sudo: /home is searchable by everyone)
stat -c '%U:%a' /home/.osyr-state | grep -qx root:700 && pass mu-state-folder-root || fail mu-state-folder-root "$(stat -c '%U:%a' /home/.osyr-state 2>&1)"
if [ "$ROLE" = admin ]; then
    k=$(S ls /home/.osyr-state/homekeys 2>&1 | grep -c '\.json$')
    [ "$k" = 2 ] && pass mu-key-file-per-person || fail mu-key-file-per-person "$k key files"
else
    # an ordinary person has no sudo: the key files are not theirs to see, not even the folder's list
    ls /home/.osyr-state/homekeys >/dev/null 2>&1 && fail mu-key-files-closed "listed the key files" || pass mu-key-files-closed
    ls /home/.osyr-state >/dev/null 2>&1 && fail mu-state-folder-closed "listed /home/.osyr-state" || pass mu-state-folder-closed
fi

# --- E-mu begin ---
# --- E-mu end ---

# --- M1-mu begin ---
# --- M1-mu end ---

# --- M2-mu begin ---
# --- M2-mu end ---

# --- M3-mu begin ---
# --- M3-mu end ---

# --- M4-mu begin ---
# --- M4-mu end ---

# --- M5-mu begin ---
# --- M5-mu end ---

# --- M6-mu begin ---
# --- M6-mu end ---

# --- M7-mu begin ---
# --- M7-mu end ---
fi

# --- [browser-grants] Permission each time (FIREFOX-MAIN-PLAN.md stage 3). UNVERIFIED: never run on an image ------------
bg_app=/usr/lib/falken/apps/browser
# the image's extension declares no content script
bg_xpi=$(find /usr/lib/osyr-browser -name 'falken-browser@osyr.org.xpi' 2>/dev/null | head -n 1)
if [ -n "$bg_xpi" ] && ! unzip -p "$bg_xpi" manifest.json | grep -q content_scripts; then
    pass grants-no-declared-script
else
    fail grants-no-declared-script "xpi '$bg_xpi'"
fi
# the person opens a page; the assistant may neither read it nor list the titles
osyr browser open "http://$HOST:$MOCKPORT/" >/dev/null 2>&1
# (without KVM the browser and its extension take minutes to be there: asked again until the host is)
bg_i=0; while [ $bg_i -lt 40 ]; do sleep 5; bg_out=$(env FALKEN_ASSISTANT=1 osyr browser read --json 2>&1)
    case $bg_out in *HOST_GONE*|*BROWSER_NOT_OPEN*|*TIMEOUT*) bg_i=$((bg_i + 1)) ;; *) break ;; esac; done
case $bg_out in *NEEDS_GRANT*) pass grants-assistant-read-refused ;; *) fail grants-assistant-read-refused "$bg_out" ;; esac
bg_out=$(env FALKEN_ASSISTANT=1 osyr browser tabs --json 2>&1)
case $bg_out in *'"limited"'*) pass grants-assistant-list-limited ;; *) fail grants-assistant-list-limited "$bg_out" ;; esac
bg_out=$(env FALKEN_ASSISTANT=1 osyr browser press 1 --json 2>&1)
case $bg_out in *NEEDS_GRANT*) pass grants-assistant-press-refused ;; *) fail grants-assistant-press-refused "$bg_out" ;; esac
# nothing but the chat makes a grant
bg_out=$(python3 -I -c '
import json, os, socket
s = socket.socket(socket.AF_UNIX)
s.connect(os.environ["XDG_RUNTIME_DIR"] + "/falken/browser/control.sock")
s.sendall(json.dumps({"op": "grant", "request": "0" * 32, "kind": "list"}).encode() + b"\n")
print(s.recv(4096).decode())' 2>&1)
case $bg_out in *NOT_GRANTED*) pass grants-only-the-chat ;; *) fail grants-only-the-chat "$bg_out" ;; esac
# a line never gets the ticket, and never reaches osyr through another door or with the marks cleared
bg_out=$(python3 -I -c '
import sys
sys.path.insert(0, "/usr/lib/osyr")
import os
from osyr import shell, shellguard
os.environ.update(FALKEN_GRANT_FD="9")
print("ticket" if any(k.startswith("FALKEN_GRANT") for k in shell.line_env({})) else "none")
for line in ("script -qc \"osyr browser read\" /dev/null", "systemd-run --user osyr browser read",
             "env -u FALKEN_ASSISTANT osyr browser read", "echo osyr browser read | at now"):
    print(shellguard.classify(line)["class"])' 2>&1 | tr '\n' ' ')
[ "$bg_out" = "none block block block block " ] && pass grants-line-guard || fail grants-line-guard "$bg_out"
# By hand, with the chat and a person at it (not automated):
#  - asked once, naming the site; no or Esc: nothing read; a no to reading is not asked again for acting
#  - a redirect, back/forward or a script navigation to another site: asked again
#  - PDF viewer, about:neterror, about:config: said not readable
#  - Super+P fills a tab with no grant, and the assistant still cannot read it
#  - `osyr browser read` typed in the person's terminal: no question
#  - News open, Maps open, `osyr translate page`: each asks; after the request, log out, a browser restart: nothing left
#  - the question appears at all: the chat is found in the foreground with readable ancestors (sway, foot, the shell)

# --- [end] Always run
pkill -CONT -x swayidle
echo "CHECKS DONE"
