/* falken-tabbar — sway's IPC and the model of the browser's tabs (sway.h). */
#include <errno.h>
#include <json.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#include "sway.h"

static const char magic[] = "i3-ipc";

int sway_connect(void)
{
	const char *path = getenv("SWAYSOCK");
	struct sockaddr_un addr = {.sun_family = AF_UNIX};
	if (!path || !*path || strlen(path) >= sizeof addr.sun_path)
		return -1;
	strcpy(addr.sun_path, path);
	int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
	if (fd < 0)
		return -1;
	if (connect(fd, (struct sockaddr *)&addr, sizeof addr) < 0) {
		close(fd);
		return -1;
	}
	return fd;
}

static int64_t now_ms(void)
{
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

/* Writes all of it, waiting at most SWAY_WAIT_MS in all */
static int write_all(int fd, const char *buf, size_t n)
{
	int64_t end = now_ms() + SWAY_WAIT_MS;
	while (n) {
		ssize_t w = send(fd, buf, n, MSG_NOSIGNAL | MSG_DONTWAIT);
		if (w > 0) {
			buf += w, n -= (size_t)w;
			continue;
		}
		if (w < 0 && errno != EAGAIN && errno != EINTR)
			return -1;
		int left = (int)(end - now_ms());
		struct pollfd p = {fd, POLLOUT, 0};
		if (left <= 0 || poll(&p, 1, left) <= 0)
			return -1;
	}
	return 0;
}

static int read_all(int fd, char *buf, size_t n, int64_t end)
{
	while (n) {
		int left = (int)(end - now_ms());
		struct pollfd p = {fd, POLLIN, 0};
		if (left <= 0)
			return -1;
		int r = poll(&p, 1, left);
		if (r < 0 && errno == EINTR)
			continue;
		if (r <= 0)
			return -1;
		ssize_t got = recv(fd, buf, n, MSG_DONTWAIT);
		if (got == 0)
			return -1;
		if (got < 0) {
			if (errno == EAGAIN || errno == EINTR)
				continue;
			return -1;
		}
		buf += got, n -= (size_t)got;
	}
	return 0;
}

int sway_send(int fd, uint32_t type, const char *payload)
{
	size_t n = payload ? strlen(payload) : 0;
	char head[14];
	uint32_t len = (uint32_t)n;
	if (n > SWAY_REPLY_MAX)
		return -1;
	memcpy(head, magic, 6);
	memcpy(head + 6, &len, 4);
	memcpy(head + 10, &type, 4);
	if (write_all(fd, head, sizeof head) < 0)
		return -1;
	return n ? write_all(fd, payload, n) : 0;
}

int sway_read(int fd, uint32_t *type, char **payload, uint32_t *len, int wait_ms)
{
	char head[14];
	int64_t end = now_ms() + wait_ms;
	*payload = NULL;
	if (read_all(fd, head, sizeof head, end) < 0 || memcmp(head, magic, 6))
		return -1;
	memcpy(len, head + 6, 4);
	memcpy(type, head + 10, 4);
	if (*len > SWAY_REPLY_MAX)
		return -1;
	char *buf = malloc((size_t)*len + 1);
	if (!buf)
		return -1;
	/* (the rest of a message that has begun comes at once: a little more time for a big tree) */
	if (read_all(fd, buf, *len, now_ms() + SWAY_WAIT_MS) < 0) {
		free(buf);
		return -1;
	}
	buf[*len] = 0;
	*payload = buf;
	return 0;
}

char *sway_ask(int fd, uint32_t type, const char *payload, uint32_t *len)
{
	uint32_t got;
	char *out;
	if (sway_send(fd, type, payload) < 0)
		return NULL;
	/* (on a socket that is subscribed, events may come before the answer: they are let go here) */
	for (int i = 0; i < 1000; i++) {
		if (sway_read(fd, &got, &out, len, SWAY_WAIT_MS) < 0)
			return NULL;
		if (got == type)
			return out;
		free(out);
	}
	return NULL;
}

/* --- The model ------------------------------------------------------------------------------------------------ */

static const char *str_of(json_object *o, const char *key)
{
	json_object *v;
	return json_object_object_get_ex(o, key, &v) && json_object_is_type(v, json_type_string)
		       ? json_object_get_string(v) : NULL;
}

static int64_t int_of(json_object *o, const char *key)
{
	json_object *v;
	return json_object_object_get_ex(o, key, &v) && json_object_is_type(v, json_type_int)
		       ? json_object_get_int64(v) : 0;
}

static int bool_of(json_object *o, const char *key)
{
	json_object *v;
	return json_object_object_get_ex(o, key, &v) && json_object_is_type(v, json_type_boolean)
		       ? json_object_get_boolean(v) : 0;
}

static json_object *array_of(json_object *o, const char *key)
{
	json_object *v;
	return json_object_object_get_ex(o, key, &v) && json_object_is_type(v, json_type_array) ? v : NULL;
}

static void rect_of(json_object *o, int *x, int *y, int *w, int *h)
{
	json_object *r;
	*x = *y = *w = *h = 0;
	if (json_object_object_get_ex(o, "rect", &r) && json_object_is_type(r, json_type_object)) {
		*x = (int)int_of(r, "x");
		*y = (int)int_of(r, "y");
		*w = (int)int_of(r, "width");
		*h = (int)int_of(r, "height");
	}
}

static json_object *parse(const char *text, size_t len)
{
	if (!text || len > SWAY_REPLY_MAX)
		return NULL;
	json_tokener *tok = json_tokener_new_ex(512);
	if (!tok)
		return NULL;
	json_object *o = json_tokener_parse_ex(tok, text, (int)len);
	if (json_tokener_get_error(tok) != json_tokener_success) {
		if (o)
			json_object_put(o);
		o = NULL;
	}
	json_tokener_free(tok);
	return o;
}

struct walk_ctx {
	tb_verify_fn verify;
	void *ctx;
};

/* Walks the tree: the browser's windows on workspace 2 and in the scratchpad, the focused container */
static void walk(struct tb_model *m, json_object *n, const char *ws, int floating, int depth,
		 const struct walk_ctx *v)
{
	if (!n || !json_object_is_type(n, json_type_object) || depth > 200)
		return;
	const char *type = str_of(n, "type");
	const char *name = str_of(n, "name");
	if (type && !strcmp(type, "workspace") && name)
		ws = name;
	if (bool_of(n, "focused")) {
		if (type && (!strcmp(type, "con") || !strcmp(type, "floating_con")))
			m->focused_con = int_of(n, "id");
		snprintf(m->focused_ws, sizeof m->focused_ws, "%s", ws ? ws : "");
	}
	int tn = tb_tab_number(str_of(n, "app_id"));
	long pid = (long)int_of(n, "pid");
	if (tn && ws && (!strcmp(ws, TB_WORKSPACE) || !strcmp(ws, "__i3_scratch")) &&
	    (pid <= 0 || !v->verify || !v->verify(tn, pid, v->ctx) || tb_model_find_n(m, tn) >= 0)) {
		m->strangers++;
	} else if (tn && ws && (!strcmp(ws, TB_WORKSPACE) || !strcmp(ws, "__i3_scratch")) &&
		   m->ntabs >= TB_TABS_MAX) {
		m->more++;
	} else if (tn && ws && (!strcmp(ws, TB_WORKSPACE) || !strcmp(ws, "__i3_scratch"))) {
		struct tb_tab *t = &m->tabs[m->ntabs++];
		memset(t, 0, sizeof *t);
		t->con = int_of(n, "id");
		t->pid = pid;
		t->n = tn;
		t->shown = !strcmp(ws, TB_WORKSPACE);
		t->floating = floating;
		t->scratch = str_of(n, "scratchpad_state") && strcmp(str_of(n, "scratchpad_state"), "none");
		t->focus_rank = 1 << 20;
		rect_of(n, &t->x, &t->y, &t->w, &t->h);
		snprintf(t->title, sizeof t->title, "%s", name ? name : "");
		if (bool_of(n, "focused"))
			m->focused_is_tab = 1;
	}
	if (type && !strcmp(type, "workspace") && name && !strcmp(name, TB_WORKSPACE)) {
		int x, y;
		m->ws2_exists = 1;
		rect_of(n, &x, &y, &m->ws2_w, &m->ws2_h);
	}
	json_object *kids = array_of(n, "nodes"), *fl = array_of(n, "floating_nodes");
	for (size_t i = 0; kids && i < json_object_array_length(kids); i++)
		walk(m, json_object_array_get_idx(kids, i), ws, floating, depth + 1, v);
	for (size_t i = 0; fl && i < json_object_array_length(fl); i++)
		walk(m, json_object_array_get_idx(fl, i), ws, 1, depth + 1, v);
}

/* Workspace 2's focus order, followed down: the tabs in the order they had the focus (0 the last) */
static void rank(struct tb_model *m, json_object *n, int *next, int depth)
{
	if (!n || depth > 200)
		return;
	int64_t id = int_of(n, "id");
	int i = tb_model_find_con(m, id);
	if (i >= 0 && m->tabs[i].shown) {
		if (m->tabs[i].focus_rank > *next)
			m->tabs[i].focus_rank = (*next)++;
		return;
	}
	json_object *focus = array_of(n, "focus");
	json_object *lists[2] = {array_of(n, "nodes"), array_of(n, "floating_nodes")};
	for (size_t f = 0; focus && f < json_object_array_length(focus); f++) {
		json_object *fid = json_object_array_get_idx(focus, f);
		if (!fid || !json_object_is_type(fid, json_type_int))
			continue;
		int64_t want = json_object_get_int64(fid);
		for (int l = 0; l < 2; l++)
			for (size_t k = 0; lists[l] && k < json_object_array_length(lists[l]); k++) {
				json_object *c = json_object_array_get_idx(lists[l], k);
				if (c && json_object_is_type(c, json_type_object) && int_of(c, "id") == want)
					rank(m, c, next, depth + 1);
			}
	}
}

static json_object *find_ws2(json_object *n, int depth)
{
	if (!n || !json_object_is_type(n, json_type_object) || depth > 200)
		return NULL;
	const char *type = str_of(n, "type"), *name = str_of(n, "name");
	if (type && !strcmp(type, "workspace") && name && !strcmp(name, TB_WORKSPACE))
		return n;
	json_object *kids = array_of(n, "nodes");
	for (size_t i = 0; kids && i < json_object_array_length(kids); i++) {
		json_object *w = find_ws2(json_object_array_get_idx(kids, i), depth + 1);
		if (w)
			return w;
	}
	return NULL;
}

static int by_n(const void *a, const void *b)
{
	const struct tb_tab *x = a, *y = b;
	return (x->n > y->n) - (x->n < y->n);
}

int tb_model_build(struct tb_model *m, const char *tree, size_t tree_len, const char *workspaces, size_t ws_len,
		   tb_verify_fn verify, void *ctx)
{
	const struct walk_ctx v = {verify, ctx};
	memset(m, 0, sizeof *m);
	m->on_show = -1;
	json_object *t = parse(tree, tree_len);
	if (!t)
		return -1;
	walk(m, t, NULL, 0, 0, &v);
	qsort(m->tabs, (size_t)m->ntabs, sizeof m->tabs[0], by_n);
	int next = 0;
	rank(m, find_ws2(t, 0), &next, 0);
	json_object_put(t);
	for (int i = 0; i < m->ntabs; i++) {
		if (!m->tabs[i].shown)
			continue;
		m->nshown++;
		if (m->on_show < 0 || m->tabs[i].focus_rank < m->tabs[m->on_show].focus_rank)
			m->on_show = i;
	}
	json_object *w = parse(workspaces, ws_len);
	if (!w || !json_object_is_type(w, json_type_array)) {
		if (w)
			json_object_put(w);
		return -1;
	}
	for (size_t i = 0; i < json_object_array_length(w); i++) {
		json_object *o = json_object_array_get_idx(w, i);
		const char *name = o ? str_of(o, "name") : NULL;
		if (name && !strcmp(name, TB_WORKSPACE)) {
			m->ws2_visible = bool_of(o, "visible");
			m->ws2_focused = bool_of(o, "focused");
			snprintf(m->ws2_output, sizeof m->ws2_output, "%s", str_of(o, "output") ? str_of(o, "output") : "");
		}
	}
	json_object_put(w);
	return 0;
}

int tb_model_fetch(int fd, struct tb_model *m, tb_verify_fn verify, void *ctx)
{
	uint32_t tl, wl;
	char *tree = sway_ask(fd, SWAY_GET_TREE, "", &tl);
	if (!tree)
		return -1;
	char *ws = sway_ask(fd, SWAY_GET_WORKSPACES, "", &wl);
	if (!ws) {
		free(tree);
		return -1;
	}
	int r = tb_model_build(m, tree, tl, ws, wl, verify, ctx);
	free(tree);
	free(ws);
	return r;
}

int tb_model_find_n(const struct tb_model *m, int n)
{
	for (int i = 0; i < m->ntabs; i++)
		if (m->tabs[i].n == n)
			return i;
	return -1;
}

int tb_model_find_con(const struct tb_model *m, int64_t con)
{
	for (int i = 0; i < m->ntabs; i++)
		if (m->tabs[i].con == con)
			return i;
	return -1;
}

int tb_show_command(const struct tb_model *m, int i, int focus, char *out, size_t outsz)
{
	size_t o = 0;
	int w;
	out[0] = 0;
	if (i < 0 || i >= m->ntabs)
		return -1;
#define PUT(...)                                                    \
	do {                                                        \
		w = snprintf(out + o, outsz - o, __VA_ARGS__);      \
		if (w < 0 || (size_t)w >= outsz - o)                \
			return -1;                                  \
		o += (size_t)w;                                     \
	} while (0)
	const struct tb_tab *t = &m->tabs[i];
	int others = 0;
	for (int j = 0; j < m->ntabs; j++)
		others += j != i && m->tabs[j].shown;
	if (t->shown && !others && !t->floating && (!focus || (m->ws2_focused && m->focused_con == t->con)))
		return 0; /* (already the one on show, with the focus when it is wanted) */
	if (focus && !m->ws2_focused)
		PUT("workspace number %s; ", TB_WORKSPACE);
	/* The tab first (workspace 2 is never left empty, so sway does not take it away), then the others hidden */
	if (!t->shown)
		PUT("[con_id=%lld] move container to workspace number %s; ", (long long)t->con, TB_WORKSPACE);
	if (!t->shown || t->floating)
		PUT("[con_id=%lld] floating disable; ", (long long)t->con);
	int ww = m->ws2_w > 100 ? m->ws2_w : 1280, wh = m->ws2_h > 100 ? m->ws2_h : 720;
	for (int j = 0; j < m->ntabs; j++) {
		if (j == i || !m->tabs[j].shown)
			continue;
		PUT("[con_id=%lld] floating enable, resize set width %d px height %d px, move scratchpad; ",
		    (long long)m->tabs[j].con, ww, wh);
	}
	if (focus)
		PUT("[con_id=%lld] focus", (long long)t->con);
#undef PUT
	while (o > 0 && (out[o - 1] == ' ' || out[o - 1] == ';'))
		out[--o] = 0;
	return (int)o;
}
