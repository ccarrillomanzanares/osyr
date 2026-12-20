/* falken-tabbar — the folders and files it uses, its log, its setting. */
#ifndef FALKEN_TABBAR_COMMON_H
#define FALKEN_TABBAR_COMMON_H

#include <stddef.h>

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
/* Writes it (whole, under another name, then renamed): 0 or -1 */
int tb_set_address_on(int on);

/* Reads a small regular file of this user's in a folder (no link followed): bytes read, or -1 */
long tb_read_small(int dirfd, const char *name, char *buf, size_t bufsz);

#endif
