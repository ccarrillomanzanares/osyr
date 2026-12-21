# OSYR: the user's interactive shell
[[ $- != *i* ]] && return
PS1='\[\e[32m\]\u@\h:\w\$\[\e[0m\] '
alias ls='ls --color=auto'
alias chat='osyr-chat'
# Tab completion of the osyr command (made from its parser: static words and file names only)
[ -r /usr/share/osyr/osyr-completion.bash ] && . /usr/share/osyr/osyr-completion.bash
