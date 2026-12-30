/* What Falken's browser extension refuses, in C, tested on the build machine (test_policy.c): the reference that
 * firefox/src/policy.js is checked against (tests/otherbrowser_b_cases.py). */
#ifndef FALKEN_POLICY_H
#define FALKEN_POLICY_H

#include <stddef.h>

/* A field whose value only the person types and nobody reads: a password, a one-time code (also a short numeric
 * "code" or "token" field, and the boxes of a code split in digits), a card's number or code. The cardholder's
 * name and the expiry are card fields but not sensitive. Postal, promo and country codes are not sensitive.
 * Any argument may be NULL. Decided from what the page declares (type, autocomplete, inputmode, maxlength: the
 * attribute as a string) and from its words (name, id, placeholder, label, of any length), in English, Spanish,
 * French, Italian and German. */
int falken_sensitive(const char *type, const char *autocomplete, const char *name, const char *id,
                     const char *placeholder, const char *label, const char *inputmode, const char *maxlength);

/* A field that belongs to a payment: a card (autocomplete cc-*, its words, the holder and the expiry too) or a
 * bank account (IBAN). Same arguments as falken_sensitive. */
int falken_card(const char *type, const char *autocomplete, const char *name, const char *id,
                const char *placeholder, const char *label, const char *inputmode, const char *maxlength);

/* A tab's name as the application gives it (FALKEN_BROWSER_TAB): letters, digits, '_' and '-', 1 to 32. */
int falken_tab_name_ok(const char *tab);

/* The link's end of a connected Unix socket is this user's (SO_PEERCRED; 1 yes, 0 no). Only the user is
 * compared: in WebKit's sandbox the web process has a PID namespace of its own (bwrap --unshare-pid), so the
 * kernel gives the link's pid as 0, which GLib's g_credentials_get_unix_user() takes for invalid data (it returns
 * -1): with it no page ever linked (7 Dec 2026, found in QEMU). */
int falken_link_peer_ok(int fd);
int falken_peer_uid_ok(long pid, long uid, long me);

/* Only http: and https: addresses are opened from the socket. */
int falken_web_address(const char *url);

/* The longest request line the extension reads, in bytes. */
#define FALKEN_LINE_MAX (256 * 1024)

#endif
