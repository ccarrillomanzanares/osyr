/* What the extension refuses: see policy.h. Plain C, no WebKit, no GLib. */
#include "policy.h"

#include <ctype.h>
#include <string.h>
#include <strings.h>

#define NORM_MAX 1024

/* Lower case, letters and digits only; the accented letters of the words below written without their accents,
 * so that "contraseña" and "código" match "contrasena" and "codigo". UTF-8 bytes of other letters are kept. */
static void squeeze(const char *s, char *out, size_t size)
{
    size_t o = 0;
    if (!s) {
        out[0] = '\0';
        return;
    }
    for (const unsigned char *p = (const unsigned char *) s; *p && o + 1 < size; p++) {
        if (p[0] == 0xc3 && p[1]) {
            unsigned char c = p[1];
            char plain = 0;
            if (c == 0xb1 || c == 0x91) plain = 'n';                  /* ñ Ñ */
            else if (c == 0xb3 || c == 0x93 || c == 0xb6 || c == 0x96) plain = 'o';  /* ó Ó ö Ö */
            else if (c == 0xa1 || c == 0x81 || c == 0xa0 || c == 0xa4 || c == 0x84) plain = 'a';
            else if (c == 0xa9 || c == 0x89 || c == 0xa8 || c == 0xaa) plain = 'e';
            else if (c == 0xad || c == 0x8d) plain = 'i';
            else if (c == 0xba || c == 0x9a || c == 0xbc || c == 0x9c) plain = 'u';
            if (plain) {
                out[o++] = plain;
                p++;
                continue;
            }
        }
        if (isalnum(*p) || *p >= 0x80)
            out[o++] = (char) tolower(*p);
    }
    out[o] = '\0';
}

/* The words of a text: split where it is not a letter or a digit, and where a small letter is followed by a
 * capital (otpCode, cardNumber). Calls fn for each one, lower case; stops when fn says so. */
static int each_word(const char *s, int (*fn)(const char *word))
{
    char w[64];
    size_t n = 0;
    unsigned char prev = 0;
    if (!s)
        return 0;
    for (const unsigned char *p = (const unsigned char *) s;; prev = *p, p++) {
        int alnum = *p && (isalnum(*p) || *p >= 0x80);
        int split = alnum && n > 0 && isupper(*p) && islower(prev);
        if (!alnum || split) {
            if (n) {
                w[n] = '\0';
                if (fn(w))
                    return 1;
                n = 0;
            }
            if (!*p)
                return 0;
            if (!alnum)
                continue;
        }
        if (n + 1 < sizeof w)
            w[n++] = (char) tolower(*p);
    }
}

static int in_list(const char *word, const char *const *list)
{
    for (; *list; list++)
        if (strcmp(word, *list) == 0)
            return 1;
    return 0;
}

static const char *const SECRET_WORDS[] = {"otp", "totp", "hotp", "pin", "pwd", "pw", "2fa", "mfa", "cvc", "cvv", "cvn",
                                           "cvc2", "cvv2", "csc", "iban", "tan", "mdp", NULL};
static const char *const SECRET_PARTS[] = {"password", "passwd", "passcode", "passphrase", "passwort", "kennwort",
                                           "contrasena", "clavedeacceso", "clavedefirma", "clavesecreta", "clavepersonal", "motdepasse", "onetime", "otpcode", "verificationcode",
                                           "securitycode", "authcode", "authenticationcode", "2facode", "smscode",
                                           "codigodeverificacion", "codigodeseguridad", "codedeverification",
                                           "bestatigungscode", "cardnumber", "cardnum", "creditcard", "debitcard",
                                           "ccnumber", "ccnum", "cardverification", "cardsecurity", "cardcode",
                                           "numerodetarjeta", "numerotarjeta", "tarjetadecredito", "numerodecarte",
                                           "kartennummer", "securecode", "pinnumber", NULL};
static const char *const CARD_WORDS[] = {"cvc", "cvv", "cvn", "cvc2", "cvv2", "csc", "iban", NULL};
static const char *const CARD_PARTS[] = {"cardnumber", "cardnum", "creditcard", "debitcard", "ccnumber", "ccnum",
                                         "cardverification", "cardsecurity", "cardcode", "cardholder", "nameoncard",
                                         "cardexp", "expirydate", "expirationdate", "tarjeta", "numerodecarte",
                                         "kartennummer", "iban", NULL};

static int secret_word(const char *w) { return in_list(w, SECRET_WORDS); }
static int card_word(const char *w) { return in_list(w, CARD_WORDS); }

static int has_part(const char *s, const char *const *parts)
{
    char n[NORM_MAX];
    squeeze(s, n, sizeof n);
    for (; *parts; parts++)
        if (strstr(n, *parts))
            return 1;
    return 0;
}

/* One autocomplete token (the attribute is a list of them: "section-x shipping cc-number"). */
static int autocomplete_has(const char *ac, int (*fn)(const char *token))
{
    char t[64];
    size_t n = 0;
    if (!ac)
        return 0;
    for (const char *p = ac;; p++) {
        if (!*p || isspace((unsigned char) *p)) {
            if (n) {
                t[n] = '\0';
                if (fn(t))
                    return 1;
                n = 0;
            }
            if (!*p)
                return 0;
            continue;
        }
        if (n + 1 < sizeof t)
            t[n++] = (char) tolower((unsigned char) *p);
    }
}

static int secret_token(const char *t)
{
    return strcmp(t, "one-time-code") == 0 || strcmp(t, "current-password") == 0 || strcmp(t, "new-password") == 0
           || strncmp(t, "cc-", 3) == 0;
}

static int card_token(const char *t) { return strncmp(t, "cc-", 3) == 0; }

static int words_say(const char *const texts[4], int (*word)(const char *), const char *const *parts)
{
    for (int i = 0; i < 4; i++)
        if (texts[i] && (each_word(texts[i], word) || has_part(texts[i], parts)))
            return 1;
    return 0;
}

int falken_sensitive(const char *type, const char *autocomplete, const char *name, const char *id,
                     const char *placeholder, const char *label)
{
    const char *texts[4] = {name, id, placeholder, label};
    if (type && strcasecmp(type, "password") == 0)
        return 1;
    if (autocomplete_has(autocomplete, secret_token))
        return 1;
    return words_say(texts, secret_word, SECRET_PARTS);
}

int falken_card(const char *type, const char *autocomplete, const char *name, const char *id,
                const char *placeholder, const char *label)
{
    const char *texts[4] = {name, id, placeholder, label};
    (void) type;
    if (autocomplete_has(autocomplete, card_token))
        return 1;
    return words_say(texts, card_word, CARD_PARTS);
}

int falken_tab_name_ok(const char *tab)
{
    size_t n = tab ? strlen(tab) : 0;
    if (n < 1 || n > 32)
        return 0;
    for (size_t i = 0; i < n; i++)
        if (!isalnum((unsigned char) tab[i]) && tab[i] != '_' && tab[i] != '-')
            return 0;
    return 1;
}

int falken_web_address(const char *url)
{
    return url && (strncasecmp(url, "https://", 8) == 0 || strncasecmp(url, "http://", 7) == 0);
}
