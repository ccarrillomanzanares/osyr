/* falken-tabbar — what the bar draws, from what it reads: window titles, the address files of cog's patch 0005,
 * application ids, the words of --send. Plain C, no library: tests/test_text.c runs it on hostile bytes.
 * Everything read is a stranger's bytes: lengths are capped, UTF-8 is checked, control, direction and invisible
 * characters are taken out, and nothing is ever run, opened or interpreted as markup. */
#ifndef FALKEN_TABBAR_TEXT_H
#define FALKEN_TABBAR_TEXT_H

#include <stddef.h>
#include <stdint.h>

#define TB_TITLE_READ  1024   /* bytes of a window title looked at */
#define TB_SITE_MAX    160    /* bytes of a site, cleaned */
#define TB_TEXT_MAX    1024   /* bytes of a cleaned text (a page title, an address line) */
#define TB_PAGE_CHARS  80     /* characters of a page title kept */
#define TB_SITE_CHARS  48     /* characters of a site kept */
#define TB_LINE_CHARS  200    /* characters of the address line kept */
#define TB_FILE_MAX    4200   /* bytes of an address file read (cog writes at most 4096 of address) */

/* Cleans text for drawing: invalid UTF-8 is U+FFFD; control characters (C0, DEL, C1) and line or paragraph
 * separators are spaces; direction marks and overrides, zero-width and other invisible characters, and tag
 * characters are taken out; runs of spaces are one; spaces at the ends go. At most max_chars characters: a longer
 * text is cut and ends with "…". Returns the bytes written (out always ends with a NUL; outsz >= 8). */
size_t tb_clean(const char *in, size_t inlen, char *out, size_t outsz, size_t max_chars);

enum tb_site_kind {
	TB_SITE_UNKNOWN = 0,  /* the title has not the shape cog gives it: no site is drawn from it */
	TB_SITE_NONE,         /* "[no site]": about:, data:, an empty view */
	TB_SITE_WEB,          /* "[host] title" */
	TB_SITE_INSECURE,     /* "[host (not secure)] title": plain http */
	TB_SITE_BLANK_POPUP,  /* "[opener's host, blank page]": a page a page opened, with no address yet */
};

struct tb_title {
	int kind;
	char site[TB_SITE_MAX];   /* the host as cog wrote it (a long one starts with "…"), or "" */
	char page[TB_TEXT_MAX];   /* the page's title, cleaned again */
};

/* Splits a window title of cog's patch 0002: "[site] page". The site is what lies between the first '[' and the
 * LAST ']' (the page's part can never hold a bracket: 0002 takes them out), and must be a plain host (letters,
 * digits, . - _ : [ ], or a cut one after "…"); anything else is TB_SITE_UNKNOWN with the whole title as the page. */
void tb_split_title(const char *title, size_t len, struct tb_title *out);

/* The letter of a site's tile: its first letter or digit (past "www." and "…"), upper case; '?' when none */
char tb_tile_letter(const char *site);

/* One of TB_TILE_COLOURS, the same for the same site */
#define TB_TILE_COLOURS 8
unsigned tb_tile_colour(const char *site);

struct tb_address {
	int valid;     /* the file had the right shape */
	long pid;      /* the cog that wrote it (its window's pid in sway must be this one) */
	int popup;     /* the view on show is a page a page opened */
	int web;       /* an http(s) address */
	int insecure;  /* plain http */
	uint64_t check;              /* tb_address_check of the whole address (a change of its query too) */
	char host[TB_SITE_MAX];      /* the host without its port; a long one keeps its end, after "…" */
	char hostport[TB_SITE_MAX];  /* the host and its port, the same way */
	char path[TB_TEXT_MAX];      /* the path, the query cut to "?…"; no user name, no fragment */
	char line[TB_TEXT_MAX + TB_SITE_MAX]; /* hostport and path ("not a web address" for any other scheme) */
};

/* An address (printable ASCII, n bytes) in pieces, by the address line's code: web, insecure, host, hostport, path,
 * line (valid and pid are left as they are). Used for cog's files and for the strip's slots. */
void tb_parse_url(const char *p, size_t n, struct tb_address *out);

/* Reads an address file of cog's patch 0005:
 *     falken-browser-bar 1\npid <N>\nview page|popup\n[keep <words>\n]address <printable ASCII>\n
 * (keep: audio typed popup cert, in that order, each at most once; falken-tabs reads them, the bar skips them)
 * Anything else (another shape, a byte outside printable ASCII, a file too long) is not valid. */
void tb_parse_address_file(const char *buf, size_t len, struct tb_address *out);

/* The short form of a site, for the tabs not on show: its registrable end (the last two labels, three for
 * "co.uk"-like endings; an address of numbers whole), never cut at its end */
void tb_short_site(const char *site, char *out, size_t n);

/* What a tab draws, piece by piece: the bar draws the marks itself (never as text next to a page's words), the site
 * in its own style and the page's title in another, so that a title cannot pass for a site or a mark */
struct tb_pieces {
	int unknown;      /* the title had not cog's shape: no site (a grey "?" tile) */
	int popup;        /* mark "Popup": the view on show is a page a page opened */
	int insecure;     /* mark "not secure": plain http */
	int blank;        /* mark "blank page": a popup with no address yet; site: its opener's */
	int no_site;      /* the view has no web address: the site piece says "no site" */
	char site[TB_SITE_MAX];   /* the whole site (on show) or its short form (others); "" when none */
	char page[TB_TEXT_MAX];   /* the page's title, cleaned */
};
void tb_tab_pieces(const struct tb_title *t, const struct tb_address *a, int on_show, struct tb_pieces *out);

/* The address line (row 2) of the tab on show, piece by piece: marks, the host (never cut at its end), the path
 * (cut first). Without a file of cog's, the title's site alone. */
struct tb_line_pieces {
	int popup, insecure, web;
	char host[TB_SITE_MAX];   /* host[:port], the title's site, or the bar's words ("no address yet"...) */
	char path[TB_TEXT_MAX];
};
void tb_line_pieces(const struct tb_title *t, const struct tb_address *a, struct tb_line_pieces *out);

/* How a site and a page share a width (pixels): the site whole when it fits with room for the page (min_page),
 * else the site alone, cut from its start, down to the width of its short form (site_min); narrower than that,
 * nothing but the tile. Returns 2 (site and page), 1 (site alone) or 0 (tile alone), with the widths. */
int tb_fit(int avail, int site_w, int site_min, int gap, int min_page, int *site_out, int *page_out);

/* N of an application id "falken-browser.t<N>" (1 to 999999999, no leading zero); 0 for any other */
int tb_tab_number(const char *app_id);

/* The words of --send (and nothing else) */
enum tb_word { TB_W_LEFT = 1, TB_W_RIGHT, TB_W_NEXT, TB_W_PREV, TB_W_ADDRESS, TB_W_DIGIT, TB_W_PIN };
/* The word's kind, with *digit 1..9 for TB_W_DIGIT; 0 for anything that is not exactly one of them */
int tb_send_word(const char *word, int *digit);

/* The strip: the person's pinned tabs and the tabs not loaded, in the bar's order (pinned first). falken-tabs
 * (browser_strip.py) keeps it in ~/.local/share/falken/browser/strip.json and writes this copy for the bar into the
 * bar's runtime folder ("strip"), one line a slot:
 *     falken-browser-strip 3
 *     slot <id: 12 hex> <flags 0..3> <tab N, or 0: not loaded> <icon> <address, or "-" for a loaded tab with none yet>
 *          <title>
 * (flags: 1 pinned, 2 asleep: put to sleep to free memory, BROWSER-PLAN 14.12, only for a tab not loaded; the id is
 * the slot's own: the bar names a slot to falken-tabs by it, never by its place; the icon is "-" or the
 * name of the site's icon file: "c" and 16 hex in the icon cache, "p" and 16 hex in the pinned tabs' copies)
 * The address is printable ASCII of an http(s) site (at most TB_ADDR_MAX bytes); the title any bytes to the line's end
 * (cleaned here). Any line of another shape makes the whole file not valid: the bar then shows the loaded tabs alone. */
#define TB_SLOTS_MAX 128
#define TB_ADDR_MAX  2048
#define TB_STRIP_MAX (TB_SLOTS_MAX * (TB_ADDR_MAX + TB_TEXT_MAX + 32) + 32)

#define TB_SLOT_ID 12
#define TB_ICON_NAME 17
struct tb_slot {
	char id[TB_SLOT_ID + 1];  /* its id (lower-case hex) */
	char icon[TB_ICON_NAME + 1]; /* its icon's file name ("c"/"p" and 16 hex), or "" */
	int pin;
	int asleep;               /* a tab not loaded that was put to sleep (its engine ended to free memory) */
	int n;                    /* the loaded tab t<n> it is, or 0: not loaded (a placeholder) */
	uint64_t check;           /* tb_address_check of its address (falken-tabs refuses a slot that changed) */
	struct tb_address addr;   /* its address in pieces (addr.valid 0: none yet) */
	char title[TB_TEXT_MAX];  /* cleaned */
};

struct tb_strip {
	int valid;
	int nslots;
	struct tb_slot slots[TB_SLOTS_MAX];
};

void tb_parse_strip(const char *buf, size_t len, struct tb_strip *out);
/* FNV-1a (64 bits) of an address's bytes: what the bar gives falken-tabs to say which slot it means */
uint64_t tb_address_check(const char *p, size_t n);

#endif
