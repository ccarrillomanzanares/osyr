#!/bin/sh
printf '\033[2mOSYR. Type, or hold Super+Space to talk.\033[0m\n\n'
printf '\033[1m> why is the laptop so slow?\033[0m\n\n'
printf '\033[2m  [osyr sys diagnose · 1.1 s]\033[0m\n'
printf 'Most likely: a \033[1mbrowser tab\033[0m has used 90%% of the processor\nfor 20 minutes. Also: 3 GB of memory free, the disk is fine.\n\n'
printf '\033[1mClose that tab?\033[0m Browser, "Live video". It cannot be undone. [y/N] '
printf '\n\n\033[32mgreen\033[0m \033[31mred\033[0m \033[33myellow\033[0m \033[34mblue\033[0m \033[35mmagenta\033[0m \033[36mcyan\033[0m \033[90mgrey\033[0m\n'
printf '\n\033[1m> \033[0m'
exec sleep 1000
