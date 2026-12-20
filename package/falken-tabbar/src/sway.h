/* falken-tabbar — sway's IPC and what the bar knows from it: the browser's tabs (cog windows falken-browser.t<N>)
 * on workspace 2 and in sway's scratchpad, which one is on show, and workspace 2's place. */
#ifndef FALKEN_TABBAR_SWAY_H
#define FALKEN_TABBAR_SWAY_H

#include <stddef.h>
#include <stdint.h>

#include "text.h"

#define SWAY_RUN_COMMAND    0
#define SWAY_GET_WORKSPACES 1
#define SWAY_SUBSCRIBE      2
#define SWAY_GET_TREE       4
#define SWAY_SEND_TICK      10
#define SWAY_EVENT          0x80000000u

#define SWAY_REPLY_MAX (32u << 20)   /* bytes of one message read */
#define SWAY_WAIT_MS   3000          /* every answer of sway is waited for this long at most */

#define TB_WORKSPACE "2"             /* the browser's workspace */
#define TB_TABS_MAX 128

/* Connects to sway ($SWAYSOCK): a descriptor, or -1 */
int sway_connect(void);
/* Sends one message; 0 or -1 */
int sway_send(int fd, uint32_t type, const char *payload);
/* Reads one message (an answer or an event), waiting at most wait_ms: 0 with *payload (NUL-ended, the caller frees
 * it), or -1 (timeout, sway gone, a message too long) */
int sway_read(int fd, uint32_t *type, char **payload, uint32_t *len, int wait_ms);
/* A request and its answer: the answer (the caller frees it) or NULL */
char *sway_ask(int fd, uint32_t type, const char *payload, uint32_t *len);

struct tb_tab {
	int64_t con;     /* sway's container id */
	int n;           /* t<N>: the order the tabs were opened in */
	int shown;       /* on workspace 2 (not in the scratchpad) */
	int floating;
	int scratch;      /* sway still has it in its scratchpad list (shown from there by a command not ours) */
	int focus_rank;  /* in workspace 2's focus order: 0 the one focused last (shown tabs only), larger the older */
	int x, y, w, h;  /* its place (shown tabs) */
	char title[TB_TITLE_READ];
};

struct tb_model {
	struct tb_tab tabs[TB_TABS_MAX];
	int ntabs;                /* sorted by n */
	int ws2_exists, ws2_visible, ws2_focused;
	char ws2_output[64];
	int ws2_w, ws2_h;         /* workspace 2's usable size */
	int64_t focused_con;      /* the container with the focus (0: none or a workspace) */
	int focused_is_tab;       /* that container is a browser tab */
	char focused_ws[64];      /* the focused workspace's name */
	int on_show;              /* index of the tab on show (the shown tab focused last), or -1 */
	int nshown;
};

/* Builds the model from sway's answers to GET_TREE and GET_WORKSPACES: 0, or -1 when they cannot be read */
int tb_model_build(struct tb_model *m, const char *tree, size_t tree_len, const char *workspaces, size_t ws_len);
/* Asks sway for both and builds the model: 0 or -1 */
int tb_model_fetch(int fd, struct tb_model *m);

/* The command that puts tab i on show on workspace 2 and every other shown tab in the scratchpad (at workspace 2's
 * size, so that a page is not drawn again at another size when it comes back); with focus, it also gives the tab
 * the focus (going to workspace 2), without it the person stays where they are. "" when nothing is to be done.
 * Returns the command's length, or -1 when it does not fit. */
int tb_show_command(const struct tb_model *m, int i, int focus, char *out, size_t outsz);
/* Index of the tab numbered n, or -1 */
int tb_model_find_n(const struct tb_model *m, int n);
int tb_model_find_con(const struct tb_model *m, int64_t con);

#endif
