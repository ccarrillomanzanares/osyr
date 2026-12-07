/* What the extension refuses: see policy.h. Plain C, no WebKit, no GLib. */
#define _GNU_SOURCE /* struct ucred */
#include "policy.h"

#include <ctype.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <unistd.h>

#define NORM_MAX 8192   /* the squeezed text is looked at in windows of this size */
#define PART_MAX 64     /* no part below is longer than this: windows overlap by this much */

/* The kinds of word the policy looks for. */
#define B_SECRET 0x01u  /* an explicit secret: password, one-time code, PIN */
#define B_CSEC 0x02u    /* a card secret: its number, its security code, an IBAN */
#define B_CWEAK 0x04u   /* "card", "tarjeta": a secret unless the field is the holder's name or the expiry */
#define B_CINFO 0x08u   /* the cardholder's name, the expiry: card, but not a secret */
#define B_CODE 0x10u    /* "code", "token": a secret when the field looks like a short numeric code */
#define B_EXCL 0x20u    /* postal, promo, country codes and the like: not a secret code */
#define B_OTPAC 0x40u   /* autocomplete one-time-code */

struct entry {
    const char *text;
    unsigned bits;
};

/* Whole words (see each_word). */
static const struct entry WORDS[] = {
    {"otp", B_SECRET}, {"totp", B_SECRET}, {"hotp", B_SECRET}, {"pin", B_SECRET | B_CODE}, {"pwd", B_SECRET},
    {"pw", B_SECRET}, {"2fa", B_SECRET}, {"mfa", B_SECRET}, {"tan", B_SECRET}, {"mdp", B_SECRET},
    {"cvc", B_CSEC}, {"cvv", B_CSEC}, {"cvn", B_CSEC}, {"cvc2", B_CSEC}, {"cvv2", B_CSEC}, {"csc", B_CSEC},
    {"iban", B_CSEC},
    {"carte", B_CWEAK}, {"carta", B_CWEAK}, {"card", B_CWEAK}, {"pan", B_CWEAK},
    {"exp", B_CINFO}, {"expiry", B_CINFO}, {"expiration", B_CINFO}, {"expires", B_CINFO}, {"caducidad", B_CINFO},
    {"vencimiento", B_CINFO}, {"titular", B_CINFO}, {"titulaire", B_CINFO},
    {"code", B_CODE}, {"codigo", B_CODE}, {"token", B_CODE}, {"codice", B_CODE}, {"clave", B_CODE},
    {"kode", B_CODE},
    {"postal", B_EXCL}, {"zip", B_EXCL}, {"postcode", B_EXCL}, {"codigopostal", B_EXCL}, {"codepostal", B_EXCL},
    {"postleitzahl", B_EXCL}, {"plz", B_EXCL}, {"cp", B_EXCL},
    {"promo", B_EXCL}, {"promotional", B_EXCL}, {"promocional", B_EXCL}, {"coupon", B_EXCL}, {"cupon", B_EXCL},
    {"discount", B_EXCL}, {"descuento", B_EXCL}, {"voucher", B_EXCL}, {"rabatt", B_EXCL}, {"gutschein", B_EXCL},
    {"country", B_EXCL}, {"area", B_EXCL}, {"dial", B_EXCL}, {"prefijo", B_EXCL}, {"prefix", B_EXCL},
    {"indicativo", B_EXCL},
    {NULL, 0}};

/* Parts of the text with only letters and digits left (squeeze): "numero de tarjeta" is "numerodetarjeta". */
static const struct entry PARTS[] = {
    {"password", B_SECRET}, {"passwd", B_SECRET}, {"passcode", B_SECRET}, {"passphrase", B_SECRET},
    {"passwort", B_SECRET}, {"kennwort", B_SECRET}, {"contrasena", B_SECRET}, {"clavedeacceso", B_SECRET},
    {"clavedefirma", B_SECRET}, {"clavesecreta", B_SECRET}, {"clavepersonal", B_SECRET}, {"motdepasse", B_SECRET},
    {"onetime", B_SECRET}, {"otpcode", B_SECRET}, {"verificationcode", B_SECRET}, {"securitycode", B_SECRET},
    {"authcode", B_SECRET}, {"authenticationcode", B_SECRET}, {"2facode", B_SECRET}, {"smscode", B_SECRET},
    {"codigodeverificacion", B_SECRET}, {"codigodeseguridad", B_SECRET}, {"codedeverification", B_SECRET},
    {"bestatigungscode", B_SECRET}, {"securecode", B_SECRET}, {"pinnumber", B_SECRET},
    {"cardnumber", B_CSEC}, {"cardnum", B_CSEC}, {"cardno", B_CSEC}, {"creditcard", B_CSEC},
    {"debitcard", B_CSEC}, {"ccnumber", B_CSEC}, {"ccnum", B_CSEC}, {"cardverification", B_CSEC},
    {"cardsecurity", B_CSEC}, {"cardcode", B_CSEC}, {"numerodetarjeta", B_CSEC}, {"numerotarjeta", B_CSEC},
    {"tarjetadecredito", B_CSEC}, {"tarjetadedebito", B_CSEC}, {"numerodecarte", B_CSEC},
    {"kartennummer", B_CSEC}, {"iban", B_CSEC},
    {"tarjeta", B_CWEAK}, {"delatarjeta", B_CWEAK},
    {"cardholder", B_CINFO}, {"nameoncard", B_CINFO}, {"cardname", B_CINFO}, {"cardexp", B_CINFO},
    {"expirydate", B_CINFO}, {"expirationdate", B_CINFO}, {"expiry", B_CINFO}, {"expiration", B_CINFO},
    {"caducidad", B_CINFO}, {"vencimiento", B_CINFO}, {"titular", B_CINFO}, {"titulaire", B_CINFO},
    {"titolare", B_CINFO}, {"intestatario", B_CINFO}, {"karteninhaber", B_CINFO}, {"ablaufdatum", B_CINFO},
    {"gultigbis", B_CINFO}, {"gueltigbis", B_CINFO}, {"validthru", B_CINFO}, {"validuntil", B_CINFO},
    {"nomsurlacarte", B_CINFO}, {"nombreenlatarjeta", B_CINFO}, {"nombredelatarjeta", B_CINFO},
    {"codigopostal", B_EXCL}, {"codepostal", B_EXCL}, {"postalcode", B_EXCL}, {"zipcode", B_EXCL},
    {"postcode", B_EXCL}, {"postleitzahl", B_EXCL}, {"promocode", B_EXCL}, {"couponcode", B_EXCL},
    {"discountcode", B_EXCL}, {"vouchercode", B_EXCL}, {"countrycode", B_EXCL}, {"areacode", B_EXCL},
    {"dialcode", B_EXCL},
    {NULL, 0}};

/* The plain letter of a two-byte UTF-8 letter 0xc3 c (accented letters written without their accent, so that
 * "contraseña" and "código" match "contrasena" and "codigo"); 0 for the others. */
static char fold_c3(unsigned char c)
{
    if (c == 0xb1 || c == 0x91) return 'n';                                  /* ñ Ñ */
    if (c == 0xb3 || c == 0x93 || c == 0xb6 || c == 0x96) return 'o';        /* ó Ó ö Ö */
    if (c == 0xa1 || c == 0x81 || c == 0xa0 || c == 0xa4 || c == 0x84) return 'a';
    if (c == 0xa9 || c == 0x89 || c == 0xa8 || c == 0xaa) return 'e';
    if (c == 0xad || c == 0x8d) return 'i';
    if (c == 0xba || c == 0x9a || c == 0xbc || c == 0x9c) return 'u';
    return 0;
}

/* Squeeze a piece of the text: lower case, letters and digits only; the UTF-8 bytes of other letters are kept.
 * Writes at most cap characters (no terminator) and moves *pp on; stops at the end of the text. */
static size_t squeeze_step(const unsigned char **pp, char *out, size_t cap)
{
    const unsigned char *p = *pp;
    size_t o = 0;
    while (*p && o < cap) {
        char plain = (p[0] == 0xc3 && p[1]) ? fold_c3(p[1]) : 0;
        if (plain) {
            out[o++] = plain;
            p += 2;
            continue;
        }
        if (isalnum(*p) || *p >= 0x80)
            out[o++] = (char) tolower(*p);
        p++;
    }
    *pp = p;
    return o;
}

/* The words of a text: split where it is not a letter or a digit, and where a small letter is followed by a
 * capital (otpCode, cardNumber). Calls fn for each one, lower case. A word of 64 letters or more is not a word
 * of any list: it is skipped whole, never cut. */
static void each_word(const char *s, void (*fn)(const char *word, void *ctx), void *ctx)
{
    char w[PART_MAX];
    size_t n = 0;
    int over = 0;
    unsigned char prev = 0;
    const unsigned char *p = (const unsigned char *) s;
    if (!s)
        return;
    for (;; p++) {
        char ch = 0;
        int alnum = 0, upper = 0;
        if (p[0] == 0xc3 && p[1] && fold_c3(p[1])) {
            ch = fold_c3(p[1]);
            alnum = 1;
            p++;
        } else if (*p && (isalnum(*p) || *p >= 0x80)) {
            ch = (char) tolower(*p);
            upper = isupper(*p);
            alnum = 1;
        }
        if (!alnum || (upper && (n > 0 || over) && islower(prev))) {
            if (n && !over) {
                w[n] = '\0';
                fn(w, ctx);
            }
            n = 0;
            over = 0;
            if (!*p)
                return;
        }
        if (alnum) {
            if (n + 1 < sizeof w)
                w[n++] = ch;
            else
                over = 1;
        }
        prev = (alnum && !isalnum(*p)) ? (unsigned char) ch : *p;   /* an accented letter counts as small */
    }
}

static void word_bits(const char *w, void *ctx)
{
    for (const struct entry *e = WORDS; e->text; e++)
        if (strcmp(w, e->text) == 0)
            *(unsigned *) ctx |= e->bits;
}

/* The parts found in the whole text, however long: it is squeezed and looked at in windows that overlap by
 * PART_MAX, so that a part cut by the end of a window is found in the next one. Memory stays bounded. */
static void part_bits(const char *s, unsigned *bits)
{
    char buf[NORM_MAX + 1];
    const unsigned char *p = (const unsigned char *) s;
    size_t keep = 0;
    if (!s)
        return;
    for (;;) {
        size_t len = keep + squeeze_step(&p, buf + keep, NORM_MAX - keep);
        buf[len] = '\0';
        for (const struct entry *e = PARTS; e->text; e++)
            if (strstr(buf, e->text))
                *bits |= e->bits;
        if (!*p)
            return;
        keep = PART_MAX;
        memmove(buf, buf + len - keep, keep);
    }
}

/* The autocomplete attribute is a list of tokens ("section-x shipping cc-number"). */
static void autocomplete_bits(const char *ac, unsigned *bits)
{
    char t[64];
    size_t n = 0;
    int over = 0;
    if (!ac)
        return;
    for (const char *p = ac;; p++) {
        if (!*p || isspace((unsigned char) *p)) {
            if (n && !over) {
                t[n] = '\0';
                if (strcmp(t, "one-time-code") == 0)
                    *bits |= B_SECRET | B_OTPAC;
                else if (strcmp(t, "current-password") == 0 || strcmp(t, "new-password") == 0)
                    *bits |= B_SECRET;
                else if (strcmp(t, "cc-name") == 0 || strcmp(t, "cc-given-name") == 0
                         || strcmp(t, "cc-additional-name") == 0 || strcmp(t, "cc-family-name") == 0
                         || strncmp(t, "cc-exp", 6) == 0)
                    *bits |= B_CINFO;
                else if (strncmp(t, "cc-", 3) == 0)
                    *bits |= B_CSEC;
                else if (strcmp(t, "postal-code") == 0 || strncmp(t, "tel", 3) == 0)
                    *bits |= B_EXCL;
            }
            n = 0;
            over = 0;
            if (!*p)
                return;
            continue;
        }
        if (n + 1 < sizeof t)
            t[n++] = (char) tolower((unsigned char) *p);
        else
            over = 1;
    }
}

/* The HTML maxlength attribute: digits only, else -1 (unknown). Very large numbers are capped. */
static long parse_maxlength(const char *s)
{
    long v = 0;
    if (!s || !*s)
        return -1;
    for (; *s; s++) {
        if (*s < '0' || *s > '9')
            return -1;
        if (v < 100000000)
            v = v * 10 + (*s - '0');
    }
    return v;
}

static unsigned field_bits(const char *autocomplete, const char *const texts[4])
{
    unsigned bits = 0;
    autocomplete_bits(autocomplete, &bits);
    for (int i = 0; i < 4; i++) {
        each_word(texts[i], word_bits, &bits);
        part_bits(texts[i], &bits);
    }
    return bits;
}

int falken_sensitive(const char *type, const char *autocomplete, const char *name, const char *id,
                     const char *placeholder, const char *label, const char *inputmode, const char *maxlength)
{
    const char *texts[4] = {name, id, placeholder, label};
    unsigned bits;
    long ml;
    int numeric, short_box;
    if (type && strcasecmp(type, "password") == 0)
        return 1;
    bits = field_bits(autocomplete, texts);
    /* A card's secrets; its holder's name and expiry are not, and "card" alone is one only without them */
    if (bits & (B_SECRET | B_CSEC))
        return 1;
    if ((bits & B_CWEAK) && !(bits & B_CINFO))
        return 1;
    /* A short numeric code, unless it is a postal, promo or country code */
    if (bits & B_EXCL)
        return 0;
    ml = parse_maxlength(maxlength);
    numeric = inputmode && strcasecmp(inputmode, "numeric") == 0;
    if ((bits & B_CODE) && (numeric || (ml >= 1 && ml <= 8)))
        return 1;
    /* One box of several for a code: a digit each */
    short_box = ml >= 1 && ml <= 2;
    if (short_box && (numeric || (type && (strcasecmp(type, "number") == 0 || strcasecmp(type, "tel") == 0))))
        return 1;
    return 0;
}

int falken_card(const char *type, const char *autocomplete, const char *name, const char *id,
                const char *placeholder, const char *label, const char *inputmode, const char *maxlength)
{
    const char *texts[4] = {name, id, placeholder, label};
    (void) type;
    (void) inputmode;
    (void) maxlength;
    return (field_bits(autocomplete, texts) & (B_CSEC | B_CWEAK | B_CINFO)) != 0;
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

int falken_peer_uid_ok(long pid, long uid, long me)
{
    (void) pid; /* 0 when the peer is outside this process's PID namespace: the link always is, seen from the sandbox */
    return uid >= 0 && uid != (long) (uid_t) -1 && uid == me;
}

int falken_link_peer_ok(int fd)
{
    struct ucred cred;
    socklen_t len = sizeof cred;
    if (fd < 0 || getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &cred, &len) != 0 || len != sizeof cred)
        return 0;
    return falken_peer_uid_ok((long) cred.pid, (long) cred.uid, (long) getuid());
}

int falken_web_address(const char *url)
{
    return url && (strncasecmp(url, "https://", 8) == 0 || strncasecmp(url, "http://", 7) == 0);
}
