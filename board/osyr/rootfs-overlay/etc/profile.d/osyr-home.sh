# OSYR: a login on a text console (tty2, the serial line, tty1's text login) reads this from /etc/profile before the
# person's own files (docs/MULTIUSER-PLAN.md 2.3.2-2.3.3). The PAM module says what the screen's osyr-session --login
# would have handled: OSYR_HOME_LOCKED=1 (the home did not open, so ~/.bash_profile cannot even be read) and
# OSYR_MUST_CHANGE=1 (an administrator chose the password); a recovery phrase still owed is the person's own file.
#  - locked home: the notice, and the console stays open (an administrator may need it to repair things: never a
#    lock-out here);
#  - an administrator's password: the same first-login steps as on the screen (osyr-session --first-login: a password
#    and a recovery phrase of their own); leaving the password empty (or Ctrl+D) logs out, as on the screen. Ctrl+C
#    and Ctrl+\ are ignored there (a subshell that ignores them, then exec: Python, sudo and the helper inherit it):
#    a login bash whose child dies of SIGINT abandons /etc/profile and gives a shell, which would skip the change.
#  - an open home (after those steps, if any): osyr-user-units in the background, as the screen's
#    osyr-session --login does: the user manager started before the home opened, so it reads the person's units
#    again and starts what they enabled (docs/MULTIUSER-PLAN.md 2.3.2, "User units after the home opens"); once per
#    login (OSYR_USER_UNITS=started for the shells started from this one), never for root.
# The screen's path sets OSYR_MUST_CHANGE=done before the login shell starts, so nothing runs twice; a graphical
# terminal (WAYLAND_DISPLAY) and a shell that is not interactive are left alone.
case $- in *i*) ;; *) return 0 ;; esac
if [ -z "$WAYLAND_DISPLAY" ] && [ "$OSYR_MUST_CHANGE" != done ]; then
    if [ "$OSYR_HOME_LOCKED" = 1 ]; then
        echo "OSYR: your home could not be opened, so your files stay locked. If you forgot your password, use"
        echo "\"Forgot your password?\" on the login screen (your recovery phrase); otherwise ask an administrator."
        echo "This text console stays open for repairs."
        cd / 2>/dev/null
        export OSYR_MUST_CHANGE=done
    else
        if [ "$OSYR_MUST_CHANGE" = 1 ] || [ -f "$HOME/.local/state/osyr/phrase-due" ]; then
            ( trap '' INT QUIT; exec /usr/bin/osyr-session --first-login ) || exit
            export OSYR_MUST_CHANGE=done
        fi
        # The home is open: the person's user manager (started before it opened) reads its units again and starts
        # what the person enabled; in the background, a subshell (no job notice). Once per login: a nested login
        # shell (bash -l, a tmux window) inherits OSYR_USER_UNITS=started; never for root (sudo -i).
        if [ "$OSYR_USER_UNITS" != started ] && [ "$(id -u)" != 0 ]; then
            ( /usr/lib/osyr/osyr-user-units >/dev/null 2>&1 & )
            export OSYR_USER_UNITS=started
        fi
    fi
fi
