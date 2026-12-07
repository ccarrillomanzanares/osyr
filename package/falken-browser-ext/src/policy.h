/* The Falken browser's web extension: what the extension refuses, kept apart from WebKit so that it is tested
 * on the build machine (test_policy.c). */
#ifndef FALKEN_POLICY_H
#define FALKEN_POLICY_H

#include <stddef.h>

/* A field whose value only the person types and nobody reads: a password, a one-time code, a card's number or
 * code. Any argument may be NULL. Decided from what the page declares (type, autocomplete) and from its words
 * (name, id, placeholder, label), in English, Spanish, French and German. */
int falken_sensitive(const char *type, const char *autocomplete, const char *name, const char *id,
                     const char *placeholder, const char *label);

/* A field that belongs to a payment: a card (autocomplete cc-*, its words) or a bank account (IBAN). */
int falken_card(const char *type, const char *autocomplete, const char *name, const char *id,
                const char *placeholder, const char *label);

/* A tab's name as the application gives it (FALKEN_BROWSER_TAB): letters, digits, '_' and '-', 1 to 32. */
int falken_tab_name_ok(const char *tab);

/* Only http: and https: addresses are opened from the socket. */
int falken_web_address(const char *url);

/* The longest request line the extension reads, in bytes. */
#define FALKEN_LINE_MAX (256 * 1024)

#endif
