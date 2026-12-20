/* The window title code of cog's patch (0002-window-title-and-address.patch), compiled apart with a stand-in for the
 * engine's view: tests/browser_cases.py puts the patch's code in front of this file (CODE_HERE). Prints one title per line
 * for each page given as "uri<TAB>title" on stdin, and for a line "@<TAB>committed<TAB>C or U<TAB>uri" the address the
 * window may name after that event (C: a load committed with that address; U: the address changed with no load). */
#include <gio/gio.h>
#include <glib.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

#include "title_code.inc"

int main(void)
{
    char line[4096];
    while (fgets(line, sizeof line, stdin)) {
        line[strcspn(line, "\n")] = 0;
        if (line[0] == '@') {
            char **f = g_strsplit(line, "\t", 4);
            if (g_strv_length(f) == 4) {
                const char *after = osyr_address_after(*f[1] ? f[1] : NULL, f[2][0] == 'C' ? OSYR_ADDRESS_COMMITTED
                                                                                          : OSYR_ADDRESS_CHANGED, f[3]);
                printf("%s\n", after ? after : "(none)");
            }
            g_strfreev(f);
            continue;
        }
        char *tab = strchr(line, '\t');
        const char *uri = NULL, *title = NULL;
        if (tab) {
            *tab = 0;
            title = tab + 1;
        }
        if (line[0])
            uri = line;
        char *t = osyr_window_title(uri, title);
        printf("%s\n", t);
        g_free(t);
    }
    return 0;
}
