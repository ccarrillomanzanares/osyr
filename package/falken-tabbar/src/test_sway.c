/* falken-tabbar — prints the model sway.c builds from a tree and a workspace list (sway's answers, as files), and
 * the command that would put each tab on show, with and without the focus. tests/tabbar_headless.py compares it with
 * the application's own (browser_app.show_command) on the same files. The third argument names the engines: "1=101,2=102"
 * (tab t1's engine has pid 101...): a window with a tab's id and another pid is not a tab. Needs json-c: built with the
 * image's toolchain and run in the image's root. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "sway.h"

static char *slurp(const char *path, size_t *len)
{
	FILE *f = fopen(path, "rb");
	if (!f)
		return NULL;
	char *buf = malloc(SWAY_REPLY_MAX + 1);
	*len = buf ? fread(buf, 1, SWAY_REPLY_MAX, f) : 0;
	fclose(f);
	if (buf)
		buf[*len] = 0;
	return buf;
}

static int verify(int n, long pid, void *ctx)
{
	const char *s = ctx;
	char want[48];
	snprintf(want, sizeof want, "%d=%ld", n, pid);
	size_t k = strlen(want);
	for (const char *p = s; (p = strstr(p, want)); p += k)
		if ((p == s || p[-1] == ',') && (p[k] == ',' || !p[k]))
			return 1;
	return 0;
}

int main(int argc, char **argv)
{
	size_t tl, wl;
	if (argc != 4)
		return 2;
	char *tree = slurp(argv[1], &tl), *ws = slurp(argv[2], &wl);
	static struct tb_model m;
	if (!tree || !ws || tb_model_build(&m, tree, tl, ws, wl, verify, argv[3]) < 0) {
		printf("unreadable\n");
		return 0;
	}
	printf("tabs");
	for (int i = 0; i < m.ntabs; i++)
		printf(" t%d:%s%s%s", m.tabs[i].n, m.tabs[i].shown ? "shown" : "hidden", m.tabs[i].floating ? ":floating" : "",
		       m.tabs[i].scratch ? ":scratch" : "");
	printf("\nstrangers %d more %d", m.strangers, m.more);
	printf("\non_show %s%d\n", m.on_show >= 0 ? "t" : "", m.on_show >= 0 ? m.tabs[m.on_show].n : -1);
	printf("ws2 exists=%d visible=%d focused=%d output=%s size=%dx%d\n", m.ws2_exists, m.ws2_visible, m.ws2_focused,
	       m.ws2_output, m.ws2_w, m.ws2_h);
	printf("focused con=%lld tab=%d ws=%s\n", (long long)m.focused_con, m.focused_is_tab, m.focused_ws);
	char cmd[16384];
	for (int i = 0; i < m.ntabs; i++)
		for (int f = 1; f >= 0; f--) {
			int r = tb_show_command(&m, i, f, cmd, sizeof cmd);
			printf("show t%d %d: %s\n", m.tabs[i].n, f, r < 0 ? "(error)" : cmd);
		}
	free(tree);
	free(ws);
	return 0;
}
