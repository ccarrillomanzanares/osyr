# OSYR: Ctrl+Z undoes and Ctrl+Y redoes what is typed at the shell prompt, as in any window (help: "Copy and paste").
# Read by the person's ~/.bashrc, and by the box's shell (osyr/box.py). Copy and paste are the terminal's (foot.ini).
#  - The terminal turns Ctrl+Z into "suspend" before the shell can read it. So the suspend key is off while the prompt
#    waits, and on again just before a command runs: Ctrl+Z still suspends a running program (fg brings it back).
#  - readline has an undo and no redo. The line as it was before each undo is kept here and put back by Ctrl+Y, only
#    while the line is still what the last undo left.
#  - A pasted text with line breaks waits for Enter: the image's readline is built with that (bracketed paste) off.
# Only the keys: nothing here runs or keeps a command.
if [[ $- == *i* && -t 0 && -z ${__osyr_keys:-} ]] && shopt -qo emacs; then
    __osyr_keys=1
    __osyr_redo=() __osyr_redo_at=() __osyr_left= __osyr_was= __osyr_was_at=0
    __osyr_undo_before() { __osyr_was=$READLINE_LINE __osyr_was_at=$READLINE_POINT; }
    __osyr_undo_after() {
        [[ $READLINE_LINE == "$__osyr_was" ]] && return
        [[ $__osyr_was == "$__osyr_left" ]] || __osyr_redo=() __osyr_redo_at=()
        __osyr_redo+=("$__osyr_was") __osyr_redo_at+=("$__osyr_was_at") __osyr_left=$READLINE_LINE
    }
    __osyr_redo_one() {
        local n=${#__osyr_redo[@]}
        ((n)) && [[ $READLINE_LINE == "$__osyr_left" ]] || return
        READLINE_LINE=${__osyr_redo[n-1]} READLINE_POINT=${__osyr_redo_at[n-1]} __osyr_left=$READLINE_LINE
        unset "__osyr_redo[n-1]" "__osyr_redo_at[n-1]"
    }
    __osyr_prompt() { __osyr_redo=() __osyr_redo_at=() __osyr_left=; stty susp undef 2>/dev/null </dev/tty; }
    __osyr_run() { stty susp '^Z' 2>/dev/null </dev/tty; }
    bind 'set enable-bracketed-paste on'
    bind -x '"\C-x\C-z1": __osyr_undo_before'
    bind '"\C-x\C-z2": undo'
    bind -x '"\C-x\C-z3": __osyr_undo_after'
    bind '"\C-z": "\C-x\C-z1\C-x\C-z2\C-x\C-z3"'
    bind -x '"\C-y": __osyr_redo_one'
    PROMPT_COMMAND+=(__osyr_prompt)
    PS0="${PS0-}"'$(__osyr_run)'
fi
