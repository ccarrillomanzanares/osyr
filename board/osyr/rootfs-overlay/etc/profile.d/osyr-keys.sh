# The prompt's editing keys in a login shell (ssh, a text console, root's): the other shells read /etc/bash.bashrc
[ -n "$BASH_VERSION" ] && [ -r /usr/share/osyr/edit-keys.bash ] && . /usr/share/osyr/edit-keys.bash
