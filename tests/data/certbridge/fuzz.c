/* Fuzz of the module's reading of the vault's answers (tests/certbridge_cases.py, built with sanitizers when the
 * compiler has them). Usage: fuzz SEED_TOKENS SEED_SIGNATURE ROUNDS. Mutates real answers and hostile ones, parses
 * them, and reads every attribute of whatever objects come out. */
#include "../../../package/osyr-vault-pkcs11/src/osyr-vault-pkcs11.c"
#include <stdio.h>

static uint32_t state = 2463534242u;
static uint32_t rnd(uint32_t n)
{
    state ^= state << 13;
    state ^= state >> 17;
    state ^= state << 5;
    return n ? state % n : 0;
}

static size_t load(const char *path, char *buf, size_t cap)
{
    FILE *f = fopen(path, "rb");
    size_t n = f ? fread(buf, 1, cap, f) : 0;
    if (f)
        fclose(f);
    return n;
}

static void walk(void)
{
    static const CK_ATTRIBUTE_TYPE types[] = { CKA_CLASS, CKA_TOKEN, CKA_PRIVATE, CKA_LABEL, CKA_ID, CKA_SUBJECT,
        CKA_ISSUER, CKA_SERIAL_NUMBER, CKA_VALUE, CKA_CERTIFICATE_TYPE, CKA_KEY_TYPE, CKA_MODULUS,
        CKA_PUBLIC_EXPONENT, CKA_EC_PARAMS, CKA_EC_POINT, CKA_SIGN, CKA_PRIVATE_EXPONENT, 0x80000001UL };
    static unsigned char sink;
    size_t i, t, k;
    pthread_mutex_lock(&lock);
    for (i = 0; i < current->count; i++) {
        current->obj[i].handle = handle_of(current, &current->obj[i]);
        for (t = 0; t < sizeof(types) / sizeof(types[0]); t++) {
            const void *p = NULL;
            CK_ULONG len = 0;
            if (attribute(&current->obj[i], types[t], &p, &len) == 1)
                for (k = 0; k < len; k++)
                    sink ^= ((const unsigned char *)p)[k];
        }
        if (find_object(current->obj[i].handle) == NULL)
            abort();
    }
    pthread_mutex_unlock(&lock);
}

static long one(const char *text, size_t len)
{
    /* (a copy of exactly len bytes: a read past the end is caught) */
    char *copy = malloc(len ? len : 1);
    unsigned char sig[SIG_MAX];
    int declined;
    long got;
    memcpy(copy, text, len);
    current = &snaps[0];
    got = parse_tokens(copy, len, current);
    if (current->count > OBJECTS_MAX || current->used > ARENA_MAX || current->certs > CERTS_MAX)
        abort();
    walk();
    parse_signature(copy, len, sig, sizeof(sig), &declined);
    {
        char nonce[NONCE_MAX + 1];
        if (parse_hello(copy, len, nonce, sizeof(nonce)) && strlen(nonce) > NONCE_MAX)
            abort();
    }
    free(copy);
    return got ? (long)current->count : -1;
}

int main(int argc, char **argv)
{
    static char seed[2][ANSWER_MAX], work[ANSWER_MAX * 2];
    size_t len[2], n, i;
    long rounds, r, parsed = 0;
    static const char *bits[] = { "{", "}", "[", "]", "\"", ":", ",", "\\", "\\u", "\\u0000", "\\ud800", "=", "==",
        "true", "false", "null", "99999999999999999999", "\"certificates\"", "\"chain\"", "\"id\"", "\"size\"",
        "\"certificate\"", "\"modulus\"", "\"ok\": true", "AAAA", "\"kind\": \"ec\"", "\xff\xfe", "\n" };
    if (argc != 4)
        return 2;
    len[0] = load(argv[1], seed[0], sizeof(seed[0]));
    len[1] = load(argv[2], seed[1], sizeof(seed[1]));
    rounds = atol(argv[3]);
    if (!len[0] || !len[1])
        return 2;
    initialized = 1;
    if (one(seed[0], len[0]) < 2)
        return 3;                       /* (the real answer must give objects) */

    /* hostile ones: deep nesting, a huge string, a huge base64 value, many certificates */
    memset(work, '[', 100000);
    one(work, 100000);
    n = (size_t)snprintf(work, sizeof(work), "{\"ok\": true, \"certificates\": [{\"label\": \"");
    memset(work + n, 'x', 700000);
    n += 700000;
    n += (size_t)snprintf(work + n, sizeof(work) - n, "\", \"id\": \"ab\"}]}");
    one(work, n);
    n = (size_t)snprintf(work, sizeof(work), "{\"ok\": true, \"certificates\": [{\"certificate\": \"");
    memset(work + n, 'A', 900000);
    n += 900000;
    n += (size_t)snprintf(work + n, sizeof(work) - n, "\"}]}");
    one(work, n);
    for (r = 0; r < 40; r++) {          /* (the same real certificates again and again, past every limit) */
        const char *open = strchr(seed[0], '['), *shut = strrchr(seed[0], ']');
        size_t item, k;
        if (!open || !shut || shut <= open)
            return 3;
        item = (size_t)(shut - open - 1);
        n = (size_t)(open - seed[0]) + 1;
        memcpy(work, seed[0], n);
        for (k = 0; k <= (size_t)r && n + item + 8 < ANSWER_MAX; k++) {
            if (k)
                work[n++] = ',';
            memcpy(work + n, open + 1, item);
            n += item;
        }
        work[n++] = ']';
        work[n++] = '}';
        one(work, n);
    }

    for (r = 0; r < rounds; r++) {
        int which = rnd(4) == 0;
        uint32_t edits = 1 + rnd(8);
        n = len[which];
        memcpy(work, seed[which], n);
        for (i = 0; i < edits && n > 1; i++) {
            uint32_t at = rnd((uint32_t)n), kind = rnd(7);
            if (kind == 0) {
                work[at] = (char)rnd(256);
            } else if (kind == 1) {
                n = at + 1;             /* cut short */
            } else if (kind == 2) {     /* a piece taken out */
                uint32_t k = 1 + rnd(rnd(2) ? 8 : 2000);
                if (at + k < n) {
                    memmove(work + at, work + at + k, n - at - k);
                    n -= k;
                }
            } else if (kind == 3) {     /* a word put in */
                const char *w = bits[rnd(sizeof(bits) / sizeof(bits[0]))];
                size_t k = strlen(w);
                if (n + k < sizeof(work)) {
                    memmove(work + at + k, work + at, n - at);
                    memcpy(work + at, w, k);
                    n += k;
                }
            } else if (kind == 4) {     /* a piece twice */
                uint32_t k = 1 + rnd(3000);
                if (at + k < n && n + k < sizeof(work)) {
                    memmove(work + at + k, work + at, n - at);
                    n += k;
                }
            } else if (kind == 5) {
                work[at] = "{}[]\",:\\="[rnd(9)];
            } else {
                work[at] ^= (char)(1 << rnd(8));
            }
        }
        if (one(work, n) >= 0)
            parsed++;
    }
    printf("rounds %ld, parsed %ld\n", rounds, parsed);
    return 0;
}
