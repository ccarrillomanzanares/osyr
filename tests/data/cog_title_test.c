/* The window title code of cog's patch (0002-window-title-and-address.patch), compiled apart with a stand-in for the
 * engine's view: tests/browser_cases.py puts the patch's code in front of this file (CODE_HERE). Prints one title per line
 * for each page given as "uri<TAB>title" on stdin. */
#include <gio/gio.h>
#include <glib.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

typedef struct { const char *uri, *title; } WebKitWebView;
static const char *webkit_web_view_get_uri(WebKitWebView *v) { return v->uri; }
static const char *webkit_web_view_get_title(WebKitWebView *v) { return v->title; }

#include "title_code.inc"

int main(void)
{
    char line[4096];
    while (fgets(line, sizeof line, stdin)) {
        line[strcspn(line, "\n")] = 0;
        char *tab = strchr(line, '\t');
        WebKitWebView v = {NULL, NULL};
        if (tab) {
            *tab = 0;
            v.title = tab + 1;
        }
        if (line[0])
            v.uri = line;
        char *t = osyr_window_title(&v);
        printf("%s\n", t);
        g_free(t);
    }
    return 0;
}
