# OSYR: read by every interactive shell that is not a login shell, before ~/.bashrc (bash is built to read it:
# board/osyr/patches/bash). Only the prompt's editing keys, the same as in every window (help: "Copy and paste").
[ -r /usr/share/osyr/edit-keys.bash ] && . /usr/share/osyr/edit-keys.bash
