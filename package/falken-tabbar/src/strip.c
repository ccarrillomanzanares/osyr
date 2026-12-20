/* falken-tabbar — the bar's order of tabs and their widths (strip.h) */
#include <fcntl.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "strip.h"

static int find_n(const struct tb_model *m, int n)
{
	for (int i = 0; i < m->ntabs; i++)
		if (m->tabs[i].n == n)
			return i;
	return -1;
}

int tb_entries(const struct tb_model *m, const struct tb_strip *s, struct tb_entry *out)
{
	unsigned char used[TB_TABS_MAX] = {0};
	int k = 0;
	int nslots = s && s->valid ? s->nslots : 0;
	for (int pass = 1; pass >= 0; pass--) { /* (the pinned slots first, whatever the file's order) */
		for (int j = 0; j < nslots && k < TB_ENTRIES_MAX; j++) {
			const struct tb_slot *sl = &s->slots[j];
			if (sl->pin != pass)
				continue;
			int t = sl->n ? find_n(m, sl->n) : -1;
			if (t >= 0 && used[t])
				t = -1; /* (two slots name one tab: the first has it) */
			if (t >= 0) {
				used[t] = 1;
			} else if (!sl->addr.web || (sl->n && !sl->pin)) {
				continue; /* (a tab that closed, or one not in sway yet: not a placeholder) */
			}
			out[k++] = (struct tb_entry){t, j, sl->pin};
		}
	}
	for (int i = 0; i < m->ntabs && k < TB_ENTRIES_MAX; i++)
		if (!used[i])
			out[k++] = (struct tb_entry){i, -1, 0};
	return k;
}

int tb_read_icon(int dirfd, const char *name, uint32_t *out)
{
	if (dirfd < 0 || !name || !name[0] || strchr(name, '/'))
		return -1;
	int fd = openat(dirfd, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
	if (fd < 0)
		return -1;
	struct stat st;
	int ok = fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && st.st_uid == getuid() && st.st_size == TB_ICON_BYTES;
	size_t got = 0;
	while (ok && got < TB_ICON_BYTES) {
		ssize_t n = read(fd, (char *)out + got, TB_ICON_BYTES - got);
		if (n <= 0)
			ok = 0;
		else
			got += (size_t)n;
	}
	char more;
	if (ok && read(fd, &more, 1) != 0)
		ok = 0; /* (it grew meanwhile: not the file that was measured) */
	close(fd);
	return ok ? 0 : -1;
}

int tb_entry_of_tab(const struct tb_entry *e, int n, int tab)
{
	for (int i = 0; tab >= 0 && i < n; i++)
		if (e[i].tab == tab)
			return i;
	return -1;
}

int tb_layout(int width, const struct tb_entry *e, int n, int on_show, int more, const struct tb_widths *wd,
	      int *x, int *w, int *new_x)
{
	int nsmall = 0;
	/* the new tab button's room is kept whatever the tabs: right after the last tab drawn, or at the end when the
	 * bar is crowded (after "+N") */
	width -= wd->new_w;
	if (width < 0)
		width = 0;
	*new_x = 0;
	for (int i = 0; i < n; i++) {
		x[i] = w[i] = 0;
		nsmall += e[i].pin && i != on_show;
	}
	if (n <= 0) {
		*new_x = more ? width : 0;
		return more;
	}
	int nbig = n - nsmall, room = width, tw = 0;
	if (nbig)
		tw = (room - nsmall * wd->pin_w) / nbig;
	if (tw > wd->tab_max_w)
		tw = wd->tab_max_w;
	int crowded = more || (nbig && tw < wd->tab_min_w) || nsmall * wd->pin_w > room;
	if (crowded) {
		room = width - wd->more_w;
		tw = nbig ? (room - nsmall * wd->pin_w) / nbig : 0;
		if (tw > wd->tab_max_w)
			tw = wd->tab_max_w;
		if (tw < wd->tab_min_w)
			tw = wd->tab_min_w;
	}
	/* from `first`, as many as fit; `first` moves on until the entry on show is among them */
	int first = 0, last = -1;
	for (;;) {
		int used = 0;
		last = first - 1;
		for (int i = first; i < n; i++) {
			int wi = e[i].pin && i != on_show ? wd->pin_w : tw;
			if (used + wi > room)
				break;
			used += wi;
			last = i;
		}
		if (on_show < 0 || on_show <= last || first >= on_show || first >= n - 1)
			break;
		first++;
	}
	int at = 0, drawn = 0;
	for (int i = first; i <= last; i++) {
		x[i] = at;
		w[i] = e[i].pin && i != on_show ? wd->pin_w : tw;
		at += w[i];
		drawn++;
	}
	*new_x = crowded ? width : at;
	return n - drawn + more;
}
