/* falken-tabbar — the folders and files it uses, its log, its setting. */
#ifndef FALKEN_TABBAR_COMMON_H
#define FALKEN_TABBAR_COMMON_H

#include <stddef.h>

#include "text.h"

#define TB_LOG_MAX (256 * 1024)   /* bytes of browser-bar.err before it is stepped aside to .old */

/* $XDG_RUNTIME_DIR/falken/browser-bar, made (0700) if missing, refused unless it is a private folder of this user
 * (path in out); 0 or -1 */
int tb_runtime_dir(char *out, size_t outsz);
/* Opens Falken's state folder's browser-bar.err (where the problem report looks) and puts it on stderr: 0 or -1 */
int tb_open_log(void);
/* One line on stderr: "falken-tabbar: <time> <what>" (the bar's own words: never a page's title or address) */
void tb_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));

/* The address line's setting (~/.config/falken/browser-bar.conf: "address on" or "address off"); off when unset */
int tb_address_on(void);
/* Sleeping tabs (BROWSER-PLAN 14.12) are on unless ~/.config/falken/browser-sleep.conf says "sleep off"
 * (falken-tabs sleep on|off writes it) */
int tb_sleep_off(void);
/* Writes it (whole, under another name, then renamed): 0 or -1 */
int tb_set_address_on(int on);

/* Reads a small regular file of this user's in a folder (no link followed): bytes read, or -1 */
long tb_read_small(int dirfd, const char *name, char *buf, size_t bufsz);

/* Whether a window with app id falken-browser.t<n> and client pid `pid` is that tab's engine: cog's file for the bar
 * (patch 0005, in the private folder dirfd) names this pid, the process is alive, of this user, and its program is
 * the browser's engine (cog, or $FALKEN_BROWSER_COG's name). 1 or 0; the file read goes to *addr when not NULL. */
int tb_verify_engine(int dirfd, int n, long pid, struct tb_address *addr);
/* Sets aside as c<N> the files t<N> whose engine is no longer running (a cog that crashed leaves its file:
 * falken-tabs keeps that tab not loaded); c<N> files older than an hour go. 0 or -1 */
int tb_prune_files(int dirfd);

/* The strip's copy for the bar ("strip" in the private folder dirfd, written by falken-tabs): parsed into *s
 * (s->valid 0 when there is none or it is not of the right shape: the loaded tabs alone are drawn) */
void tb_read_strip(int dirfd, struct tb_strip *s);

/* Starts falken-tabs (the person's own program for the strip: /usr/bin/falken-tabs; $FALKEN_TABS in a build with
 * -DTB_TEST_HOOKS, the tests' only) with these
 * words, not waited for here (the caller reaps it): its output goes nowhere, its errors to this log. pid or -1. */
long tb_spawn_tabs(const char *const words[]);
/* osyr-web-prompt --new-tab: the address prompt, empty, for a new tab (the bar's "+" button) */
long tb_spawn_new_tab_prompt(void);

#endif
