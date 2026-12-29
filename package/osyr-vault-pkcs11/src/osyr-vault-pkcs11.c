/*
 * libosyr-vault-pkcs11.so: OSYR's password vault as a PKCS#11 module for OSYR Browser
 * (docs/FIREFOX-MAIN-PLAN.md, stage 4b; docs/SECURITY.md, 13b).
 *
 * The browser loads it by policy and sees a read-only token with no PIN: the person's certificates, their chains and
 * a handle for each private key. It holds no key and no secret. Every call that needs something is a line of JSON to
 * the vault's socket ($XDG_RUNTIME_DIR/osyr/passwords/vault.sock):
 *
 *     {"op": "certificate-hello"}                              answered with a number for one request (nonce)
 *     {"nonce", "op": "certificate-tokens"}                    the certificates, public parts only
 *     {"nonce", "op": "certificate-sign", "id", "how", "digest"}   a signature, made inside the vault
 *
 * One connection, one hello, one request. The vault checks that every piece is written by the process that
 * connected, so a connection handed to another program says nothing for the browser.
 *
 * The vault decides who may ask (the browser's main process) and asks the person in its own window. A locked vault
 * (no socket, or an answer that is not a list) means no token. It runs inside the browser's main process, so it is
 * small and bounded: fixed buffers, every length checked, and the vault's answers parsed as if they were hostile.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <poll.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#include <p11-kit/pkcs11.h>

#define SLOT_ID 1UL
#define CERTS_MAX 16          /* person certificates shown */
#define CHAIN_PER_CERT 10     /* (the vault keeps at most 10) */
#define CHAIN_MAX 64          /* authorities' certificates shown in all */
#define OBJECTS_MAX (CERTS_MAX * 2 + CHAIN_MAX)
#define REGISTRY_MAX 256
#define ANSWER_MAX (1 << 20)  /* bytes of one answer of the vault */
#define ARENA_MAX (512 * 1024)
#define DER_MAX 8192
#define NAME_MAX_DER 1024
#define SERIAL_MAX 64
#define ID_MAX 12             /* the vault's certificate id: 12 hex letters */
#define LABEL_MAX 200
#define SIG_MAX 1024
#define DATA_MAX 128          /* what is signed: a digest or a DigestInfo */
#define SESSIONS_MAX 64
#define DEPTH_MAX 8
#define CACHE_MS 1000         /* how long a list of the vault is believed */
#define NONCE_MAX 64
#define LIST_TIMEOUT_MS 4000
#define TOKENS_TIMEOUT_MS 15000 /* the list's answer, once the vault has answered the hello */
#define SIGN_TIMEOUT_MS 75000 /* the vault answers a signature within 70 s (the browser's network waits) */
#define QUIET_MS 30000        /* after a vault that did not answer in time, it is left alone this long */

#define KIND_NONE 0
#define KIND_RSA 1
#define KIND_EC 2

typedef struct { uint32_t off, len; } span;

typedef struct {
    CK_OBJECT_CLASS cls;
    CK_OBJECT_HANDLE handle;
    int kind;                       /* of a private key */
    char id[ID_MAX + 1];            /* of a person's certificate and its key */
    span label, value, subject, issuer, serial, modulus, exponent, ec_params, ec_point;
    size_t sig_len;
} object;

typedef struct {
    object obj[OBJECTS_MAX];
    size_t count;
    unsigned char arena[ARENA_MAX];
    size_t used;
    int certs;                      /* person certificates */
} snapshot;

typedef struct {
    int used;
    int finding;
    CK_OBJECT_HANDLE found[OBJECTS_MAX];
    size_t nfound, at;
    int signing;
    int kind;                       /* KIND_* of the key being signed with */
    char how[12];
    size_t digest_len;              /* what the mechanism's parameters promise, or 0 */
    char id[ID_MAX + 1];
    size_t sig_len;
} session;

typedef struct { uint64_t hash; uint32_t len; CK_OBJECT_CLASS cls; CK_OBJECT_HANDLE handle; } known;

/* lock: the objects, sessions and state. io_lock: one refresh at a time (its buffers). Neither is held while the
 * vault is asked to sign: the person may take a minute. */
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t io_lock = PTHREAD_MUTEX_INITIALIZER;
static _Atomic int initialized;
static snapshot snaps[2];
static snapshot *current = &snaps[0];
static session sessions[SESSIONS_MAX];
static known registry[REGISTRY_MAX];
static size_t registry_count;
static CK_OBJECT_HANDLE next_handle = 1;
static int64_t refreshed_at;
static _Atomic int refreshed;
static _Atomic long long quiet_until;
static char answer_buf[ANSWER_MAX + 1];

static int64_t now_ms(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0)
        return 0;
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static void append(char *out, size_t cap, size_t *n, const char *text)
{
    size_t k = strlen(text);
    if (*n + k < cap) {
        memcpy(out + *n, text, k);
        *n += k;
    }
}

/* --- The vault's socket ------------------------------------------------------------------------------------- */

static int wait_fd(int fd, short events, int64_t deadline)
{
    for (;;) {
        int64_t left = deadline - now_ms();
        struct pollfd p = { fd, events, 0 };
        int r;
        if (left <= 0)
            return -1;
        r = poll(&p, 1, left > 1000000 ? 1000000 : (int)left);
        if (r > 0)
            return 0;
        if (r < 0 && errno != EINTR)
            return -1;
    }
}

static int parse_hello(const char *text, size_t len, char *nonce, size_t cap);

/* 0, -1 (broken) or -2 (not in time). */
static int send_all(int fd, const char *line, size_t len, int64_t deadline)
{
    size_t sent = 0;
    while (sent < len) {
        ssize_t k;
        if (wait_fd(fd, POLLOUT, deadline) != 0)
            return -2;
        k = send(fd, line + sent, len - sent, MSG_NOSIGNAL | MSG_DONTWAIT);
        if (k < 0 && (errno == EINTR || errno == EAGAIN))
            continue;
        if (k <= 0)
            return -1;
        sent += (size_t)k;
    }
    return 0;
}

/* One line into out (cap bytes, NUL added): its length, -1 (broken, too long) or -2 (not in time). */
static long read_line(int fd, char *out, size_t cap, int64_t deadline)
{
    size_t got = 0;
    for (;;) {
        ssize_t k;
        char *nl;
        if (got + 1 >= cap)
            return -1;
        if (wait_fd(fd, POLLIN, deadline) != 0)
            return -2;
        k = recv(fd, out + got, cap - 1 - got, MSG_DONTWAIT);
        if (k < 0 && (errno == EINTR || errno == EAGAIN))
            continue;
        if (k <= 0)
            return -1;
        nl = memchr(out + got, '\n', (size_t)k);
        got += (size_t)k;
        if (nl != NULL) {
            got = (size_t)(nl - out);
            out[got] = '\0';
            return (long)got;
        }
    }
}

/* One request: hello, then the request with the nonce. body: the request after its nonce, to the newline. The
 * answer's line into out: its length, or -1. */
static long ask_vault(const char *body, size_t len, char *out, size_t cap, int timeout_ms)
{
    static const char hello[] = "{\"op\": \"certificate-hello\"}\n";
    struct sockaddr_un addr;
    const char *run = getenv("XDG_RUNTIME_DIR");
    static const char tail[] = "/osyr/passwords/vault.sock";
    char nonce[NONCE_MAX + 1], start[NONCE_MAX + 32];
    struct ucred cred;
    socklen_t clen = sizeof(cred);
    int64_t begun = now_ms(), deadline = begun + timeout_ms, soon = begun + LIST_TIMEOUT_MS;
    size_t n, k = 0;
    long got;
    int fd, r;

    if (run == NULL || run[0] != '/' || begun < quiet_until)
        return -1;
    n = strlen(run);
    memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX;
    if (n + sizeof(tail) > sizeof(addr.sun_path))
        return -1;
    memcpy(addr.sun_path, run, n);
    memcpy(addr.sun_path + n, tail, sizeof(tail));
    /* (non-blocking: a vault with its queue full fails the connection at once instead of holding the browser) */
    fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd < 0)
        return -1;
    got = -1;
    if (connect(fd, (struct sockaddr *)&addr, sizeof(addr)) != 0)
        goto done;
    if (getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &cred, &clen) != 0 || cred.uid != getuid())
        goto done;
    if ((r = send_all(fd, hello, sizeof(hello) - 1, soon)) != 0) {
        got = r;
        goto done;
    }
    got = read_line(fd, out, cap, soon);
    if (got < 0)
        goto done;
    if (!parse_hello(out, (size_t)got, nonce, sizeof(nonce))) {
        got = -1;
        goto done;
    }
    append(start, sizeof(start), &k, "{\"nonce\": \"");
    append(start, sizeof(start), &k, nonce);
    append(start, sizeof(start), &k, "\", ");
    if ((r = send_all(fd, start, k, deadline)) != 0 || (r = send_all(fd, body, len, deadline)) != 0) {
        got = r;
        goto done;
    }
    got = read_line(fd, out, cap, deadline);
done:
    close(fd);
    if (got == -2)
        quiet_until = now_ms() + QUIET_MS;
    return got < 0 ? -1 : got;
}

/* --- JSON, as hostile input --------------------------------------------------------------------------------- */

/* bad: not what it should be, the whole answer is refused. over: an item holds something over a limit, and that
 * item alone is dropped. */
typedef struct { const char *p, *end; int bad, over; } json;

static void skip_space(json *j)
{
    while (j->p < j->end && (*j->p == ' ' || *j->p == '\t' || *j->p == '\r' || *j->p == '\n'))
        j->p++;
}

static int take(json *j, char c)
{
    skip_space(j);
    if (!j->bad && j->p < j->end && *j->p == c) {
        j->p++;
        return 1;
    }
    return 0;
}

static int need(json *j, char c)
{
    if (take(j, c))
        return 1;
    j->bad = 1;
    return 0;
}

static int hexval(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

/* A string: decoded into out (cap bytes with the NUL) when out is not NULL. Its length, or -1 (bad, or too long for
 * out; a too long string that is only skipped is fine). */
static long string(json *j, char *out, size_t cap)
{
    size_t n = 0;
    int over = 0;
    if (!need(j, '"'))
        return -1;
    while (j->p < j->end) {
        unsigned char c = (unsigned char)*j->p++;
        unsigned char enc[4];
        size_t k = 1, i;
        if (c == '"') {
            if (out != NULL) {
                if (over || n >= cap)
                    return -1;
                out[n] = '\0';
            }
            return (long)n;
        }
        if (c < 0x20)
            break;
        enc[0] = c;
        if (c == '\\') {
            if (j->p >= j->end)
                break;
            c = (unsigned char)*j->p++;
            switch (c) {
            case '"': case '\\': case '/': enc[0] = c; break;
            case 'b': enc[0] = '\b'; break;
            case 'f': enc[0] = '\f'; break;
            case 'n': enc[0] = '\n'; break;
            case 'r': enc[0] = '\r'; break;
            case 't': enc[0] = '\t'; break;
            case 'u': {
                uint32_t u = 0;
                if (j->end - j->p < 4)
                    goto bad;
                for (i = 0; i < 4; i++) {
                    int h = hexval(*j->p++);
                    if (h < 0)
                        goto bad;
                    u = u * 16 + (uint32_t)h;
                }
                /* (a NUL would cut a C string; surrogates are not characters: U+FFFD) */
                if (u == 0 || (u >= 0xD800 && u <= 0xDFFF))
                    u = 0xFFFD;
                if (u < 0x80) {
                    enc[0] = (unsigned char)u;
                } else if (u < 0x800) {
                    enc[0] = (unsigned char)(0xC0 | (u >> 6));
                    enc[1] = (unsigned char)(0x80 | (u & 63));
                    k = 2;
                } else {
                    enc[0] = (unsigned char)(0xE0 | (u >> 12));
                    enc[1] = (unsigned char)(0x80 | ((u >> 6) & 63));
                    enc[2] = (unsigned char)(0x80 | (u & 63));
                    k = 3;
                }
                break;
            }
            default:
                goto bad;
            }
        }
        if (out != NULL) {
            for (i = 0; i < k; i++) {
                if (n + 1 < cap)
                    out[n++] = (char)enc[i];
                else
                    over = 1;
            }
        } else {
            n += k;
        }
    }
bad:
    j->bad = 1;
    return -1;
}

static void skip_value(json *j, int depth)
{
    skip_space(j);
    if (j->bad || j->p >= j->end || depth > DEPTH_MAX) {
        j->bad = 1;
        return;
    }
    if (*j->p == '"') {
        string(j, NULL, 0);
    } else if (*j->p == '{' || *j->p == '[') {
        char open = *j->p++, shut = open == '{' ? '}' : ']';
        if (take(j, shut))
            return;
        do {
            if (open == '{') {
                if (string(j, NULL, 0) < 0 || !need(j, ':'))
                    return;
            }
            skip_value(j, depth + 1);
        } while (!j->bad && take(j, ','));
        need(j, shut);
    } else {
        /* a number, true, false or null */
        const char *s = j->p;
        while (j->p < j->end && strchr("+-.0123456789eEtrufalsn", *j->p) != NULL && *j->p != '\0')
            j->p++;
        if (j->p == s)
            j->bad = 1;
    }
}

/* The next key of the object being read (its '{' taken; *first is 1 before the first): 0 at its end. A key too long
 * to be one of ours comes out as "". */
static int next_key(json *j, int *first, char *key, size_t cap)
{
    if (j->bad || take(j, '}'))
        return 0;
    if (!*first && !need(j, ','))
        return 0;
    *first = 0;
    skip_space(j);
    {
        json probe = *j;
        if (string(&probe, key, cap) < 0) {
            if (probe.bad) {
                j->bad = 1;
                return 0;
            }
            key[0] = '\0';
        }
        *j = probe;
    }
    return need(j, ':');
}

static int b64val(char c)
{
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return c - 'a' + 26;
    if (c >= '0' && c <= '9') return c - '0' + 52;
    if (c == '+') return 62;
    if (c == '/') return 63;
    return -1;
}

/* Strict base64 (padded, nothing else) into out: the number of bytes, or -1. */
static long unbase64(const char *in, size_t len, unsigned char *out, size_t cap)
{
    size_t i, n = 0;
    if (len == 0 || len % 4 != 0)
        return -1;
    for (i = 0; i < len; i += 4) {
        int a = b64val(in[i]), b = b64val(in[i + 1]);
        int c = b64val(in[i + 2]), d = b64val(in[i + 3]);
        int last = i + 4 == len;
        int pad = 0;
        uint32_t v;
        if (a < 0 || b < 0)
            return -1;
        if (c < 0) {
            if (!last || in[i + 2] != '=' || in[i + 3] != '=')
                return -1;
            c = d = 0;
            pad = 2;
        } else if (d < 0) {
            if (!last || in[i + 3] != '=')
                return -1;
            d = 0;
            pad = 1;
        }
        v = (uint32_t)a << 18 | (uint32_t)b << 12 | (uint32_t)c << 6 | (uint32_t)d;
        if (n + 3 - (size_t)pad > cap)
            return -1;
        out[n++] = (unsigned char)(v >> 16);
        if (pad < 2)
            out[n++] = (unsigned char)(v >> 8);
        if (pad < 1)
            out[n++] = (unsigned char)v;
    }
    return (long)n;
}

/* A base64 string of at most max bytes, appended to the snapshot's arena. */
static int field(json *j, snapshot *s, size_t max, span *out)
{
    const char *from;
    size_t len;
    long n;
    skip_space(j);
    from = j->p + 1;
    if (string(j, NULL, 0) < 0)
        return 0;
    len = (size_t)(j->p - 1 - from);
    if (ARENA_MAX - s->used < max)
        max = ARENA_MAX - s->used;
    if (len >= 4 && len % 4 == 0 && len / 4 * 3 - (from[len - 1] == '=') - (from[len - 2] == '=') > max) {
        j->over = 1;
        return 0;
    }
    /* (base64 has no escapes: a backslash fails the decoding) */
    n = unbase64(from, len, s->arena + s->used, max);
    if (n <= 0) {
        j->bad = 1;
        return 0;
    }
    out->off = (uint32_t)s->used;
    out->len = (uint32_t)n;
    s->used += (size_t)n;
    return 1;
}

static int store(snapshot *s, const void *p, size_t n, span *out)
{
    if (n > ARENA_MAX - s->used)
        return 0;
    memcpy(s->arena + s->used, p, n);
    out->off = (uint32_t)s->used;
    out->len = (uint32_t)n;
    s->used += n;
    return 1;
}

static int same(const snapshot *s, span a, span b)
{
    return a.len == b.len && memcmp(s->arena + a.off, s->arena + b.off, a.len) == 0;
}

/* One authority's certificate of a chain: kept once, and only when whole. */
static void chain_item(json *j, snapshot *s, int *chain_count)
{
    object o;
    char key[24];
    int first = 1, outer = j->over;
    size_t i, mark = s->used;
    memset(&o, 0, sizeof(o));
    o.cls = CKO_CERTIFICATE;
    j->over = 0;
    if (!need(j, '{'))
        return;
    while (next_key(j, &first, key, sizeof(key))) {
        if (strcmp(key, "certificate") == 0)
            field(j, s, DER_MAX, &o.value);
        else if (strcmp(key, "subject") == 0)
            field(j, s, NAME_MAX_DER, &o.subject);
        else if (strcmp(key, "issuer") == 0)
            field(j, s, NAME_MAX_DER, &o.issuer);
        else if (strcmp(key, "serial") == 0)
            field(j, s, SERIAL_MAX, &o.serial);
        else
            skip_value(j, 2);
    }
    if (j->bad || j->over || !o.value.len || !o.subject.len || !o.issuer.len || !o.serial.len)
        goto drop;
    for (i = 0; i < s->count; i++)
        if (s->obj[i].cls == CKO_CERTIFICATE && same(s, s->obj[i].value, o.value))
            goto drop;
    if (*chain_count >= CHAIN_MAX || s->count >= OBJECTS_MAX || !store(s, "authority", 9, &o.label))
        goto drop;
    (*chain_count)++;
    s->obj[s->count++] = o;
    j->over = outer;
    return;
drop:
    s->used = mark;
    j->over = outer;
}

/* One of the person's certificates, its key and its chain. */
static void cert_item(json *j, snapshot *s, int *chain_count)
{
    object c, k;
    char key[24], id[ID_MAX + 2] = "", kind[8] = "", label[LABEL_MAX];
    long size = 0;
    int first = 1, mark_chain = *chain_count;
    size_t i, n, mark = s->used, mark_count = s->count;
    j->over = 0;
    memset(&c, 0, sizeof(c));
    memset(&k, 0, sizeof(k));
    label[0] = '\0';
    if (!need(j, '{'))
        return;
    while (next_key(j, &first, key, sizeof(key))) {
        if (strcmp(key, "id") == 0) {
            if (string(j, id, sizeof(id)) < 0 && !j->bad)
                j->over = 1;
        } else if (strcmp(key, "kind") == 0) {
            if (string(j, kind, sizeof(kind)) < 0 && !j->bad)
                j->over = 1;
        } else if (strcmp(key, "label") == 0) {
            if (string(j, label, sizeof(label)) < 0 && !j->bad)
                j->over = 1;
        } else if (strcmp(key, "size") == 0) {
            skip_space(j);
            size = 0;
            for (; j->p < j->end && *j->p >= '0' && *j->p <= '9'; j->p++)
                if (size <= SIG_MAX)
                    size = size * 10 + (*j->p - '0');
        } else if (strcmp(key, "certificate") == 0) {
            field(j, s, DER_MAX, &c.value);
        } else if (strcmp(key, "subject") == 0) {
            field(j, s, NAME_MAX_DER, &c.subject);
        } else if (strcmp(key, "issuer") == 0) {
            field(j, s, NAME_MAX_DER, &c.issuer);
        } else if (strcmp(key, "serial") == 0) {
            field(j, s, SERIAL_MAX, &c.serial);
        } else if (strcmp(key, "modulus") == 0) {
            field(j, s, SIG_MAX, &k.modulus);
        } else if (strcmp(key, "exponent") == 0) {
            field(j, s, 8, &k.exponent);
        } else if (strcmp(key, "ec_params") == 0) {
            field(j, s, 32, &k.ec_params);
        } else if (strcmp(key, "ec_point") == 0) {
            field(j, s, 200, &k.ec_point);
        } else if (strcmp(key, "chain") == 0) {
            int items = 0;
            if (!need(j, '['))
                return;
            if (!take(j, ']')) {
                do {
                    if (items++ < CHAIN_PER_CERT)
                        chain_item(j, s, chain_count);
                    else
                        skip_value(j, 2);
                } while (!j->bad && take(j, ','));
                need(j, ']');
            }
        } else {
            skip_value(j, 2);
        }
    }
    if (j->bad || j->over || s->certs >= CERTS_MAX || s->count + 2 > OBJECTS_MAX)
        goto drop;
    n = strlen(id);
    if (n == 0 || n > ID_MAX)
        goto drop;
    for (i = 0; i < n; i++)
        if (strchr("0123456789abcdef", id[i]) == NULL)
            goto drop;
    if (strcmp(kind, "rsa") == 0) {
        k.kind = KIND_RSA;
        if (!k.modulus.len || !k.exponent.len || size != (long)k.modulus.len || size < 128)
            goto drop;
    } else if (strcmp(kind, "ec") == 0) {
        k.kind = KIND_EC;
        if (!k.ec_params.len || !k.ec_point.len || (size != 64 && size != 96 && size != 132))
            goto drop;
    } else {
        goto drop;
    }
    if (!c.value.len || !c.subject.len || !c.issuer.len || !c.serial.len)
        goto drop;
    for (i = 0; i < s->count; i++)   /* (the same certificate listed twice) */
        if (s->obj[i].cls == CKO_CERTIFICATE && s->obj[i].id[0] && same(s, s->obj[i].value, c.value))
            goto drop;
    if (!store(s, label[0] ? label : id, strlen(label[0] ? label : id), &c.label))
        goto drop;
    /* The person's own certificate also named in a chain: it stays the person's, the authority's copy goes */
    for (i = 0; i < s->count; i++) {
        if (s->obj[i].cls == CKO_CERTIFICATE && !s->obj[i].id[0] && same(s, s->obj[i].value, c.value)) {
            memmove(&s->obj[i], &s->obj[i + 1], (s->count - i - 1) * sizeof(s->obj[0]));
            s->count--;
            (*chain_count)--;
            break;
        }
    }
    c.cls = CKO_CERTIFICATE;
    memcpy(c.id, id, n + 1);
    k.cls = CKO_PRIVATE_KEY;
    memcpy(k.id, id, n + 1);
    k.label = c.label;
    k.subject = c.subject;
    k.value = c.value;           /* (not an attribute of a key: only what names it in the registry) */
    k.sig_len = (size_t)size;
    s->obj[s->count++] = c;
    s->obj[s->count++] = k;
    s->certs++;
    return;
drop:                            /* (with its chain: the room it took is given back) */
    s->used = mark;
    s->count = mark_count;
    *chain_count = mark_chain;
}

/* The answer to certificate-tokens into a snapshot; 0 (and an empty snapshot) for anything that is not one. */
static int parse_tokens(const char *text, size_t len, snapshot *s)
{
    json j = { text, text + len, 0, 0 };
    char key[24];
    int first = 1, ok = 0, chain_count = 0;
    s->count = 0;
    s->used = 0;
    s->certs = 0;
    if (!need(&j, '{'))
        goto no;
    while (next_key(&j, &first, key, sizeof(key))) {
        if (strcmp(key, "ok") == 0) {
            skip_space(&j);
            ok = j.end - j.p >= 4 && memcmp(j.p, "true", 4) == 0;
            skip_value(&j, 1);
        } else if (strcmp(key, "certificates") == 0) {
            if (!need(&j, '['))
                goto no;
            if (!take(&j, ']')) {
                do {
                    cert_item(&j, s, &chain_count);
                } while (!j.bad && take(&j, ','));
                need(&j, ']');
            }
        } else {
            skip_value(&j, 1);
        }
    }
    skip_space(&j);
    if (!j.bad && ok && j.p == j.end)
        return 1;
no:
    s->count = 0;
    s->used = 0;
    s->certs = 0;
    return 0;
}

/* The answer to certificate-hello: its nonce (base64 letters only, so it goes into a request as it is). */
static int parse_hello(const char *text, size_t len, char *nonce, size_t cap)
{
    json j = { text, text + len, 0, 0 };
    char key[24];
    int first = 1, ok = 0;
    size_t i;
    nonce[0] = '\0';
    if (!need(&j, '{'))
        return 0;
    while (next_key(&j, &first, key, sizeof(key))) {
        if (strcmp(key, "ok") == 0) {
            skip_space(&j);
            ok = j.end - j.p >= 4 && memcmp(j.p, "true", 4) == 0;
            skip_value(&j, 1);
        } else if (strcmp(key, "nonce") == 0) {
            if (string(&j, nonce, cap) < 0)
                j.bad = 1;
        } else {
            skip_value(&j, 1);
        }
    }
    skip_space(&j);
    if (j.bad || !ok || j.p != j.end || !nonce[0])
        return 0;
    for (i = 0; nonce[i]; i++)
        if (b64val(nonce[i]) < 0 && nonce[i] != '=')
            return 0;
    return 1;
}

/* The answer to certificate-sign: the signature's length, or -1. declined: the person (or nobody) said no. */
static long parse_signature(const char *text, size_t len, unsigned char *out, size_t cap, int *declined)
{
    json j = { text, text + len, 0, 0 };
    char key[24], code[24] = "";
    int first = 1, ok = 0;
    long n = -1;
    *declined = 0;
    if (!need(&j, '{'))
        return -1;
    while (next_key(&j, &first, key, sizeof(key))) {
        if (strcmp(key, "ok") == 0) {
            skip_space(&j);
            ok = j.end - j.p >= 4 && memcmp(j.p, "true", 4) == 0;
            skip_value(&j, 1);
        } else if (strcmp(key, "code") == 0) {
            if (string(&j, code, sizeof(code)) < 0)
                j.bad = 1;
        } else if (strcmp(key, "signature") == 0) {
            const char *from;
            skip_space(&j);
            from = j.p + 1;
            if (string(&j, NULL, 0) >= 0)
                n = unbase64(from, (size_t)(j.p - 1 - from), out, cap);
        } else {
            skip_value(&j, 1);
        }
    }
    skip_space(&j);
    if (j.bad || j.p != j.end)
        return -1;
    if (!ok) {
        *declined = strcmp(code, "DECLINED") == 0 || strcmp(code, "UNANSWERED") == 0
                    || strcmp(code, "CANCELLED") == 0;
        return -1;
    }
    return n;
}

/* --- The list of objects ------------------------------------------------------------------------------------ */

static CK_OBJECT_HANDLE handle_of(const snapshot *s, const object *o)
{
    uint64_t h = 1469598103934665603ULL;   /* FNV-1a of the certificate: a name that stays between lists */
    size_t i;
    for (i = 0; i < o->value.len; i++)
        h = (h ^ s->arena[o->value.off + i]) * 1099511628211ULL;
    for (i = 0; i < registry_count; i++)
        if (registry[i].hash == h && registry[i].len == o->value.len && registry[i].cls == o->cls)
            return registry[i].handle;
    if (registry_count >= REGISTRY_MAX)
        registry_count = 0;              /* (the old handles stay unused: next_handle only grows) */
    registry[registry_count].hash = h;
    registry[registry_count].len = o->value.len;
    registry[registry_count].cls = o->cls;
    registry[registry_count].handle = next_handle;
    registry_count++;
    return next_handle++;
}

/* Asks the vault for the list when the one held is older than CACHE_MS. Not to be called with lock held. */
static void refresh(void)
{
    static const char req[] = "\"op\": \"certificate-tokens\"}\n";
    snapshot *spare;
    long n;
    size_t i;

    pthread_mutex_lock(&io_lock);
    if (refreshed && now_ms() - refreshed_at < CACHE_MS) {
        pthread_mutex_unlock(&io_lock);
        return;
    }
    /* (current changes only here, under io_lock) */
    spare = current == &snaps[0] ? &snaps[1] : &snaps[0];
    n = ask_vault(req, sizeof(req) - 1, answer_buf, sizeof(answer_buf), TOKENS_TIMEOUT_MS);
    if (n < 0 || !parse_tokens(answer_buf, (size_t)n, spare)) {
        spare->count = 0;
        spare->used = 0;
        spare->certs = 0;
    }
    pthread_mutex_lock(&lock);
    for (i = 0; i < spare->count; i++)
        spare->obj[i].handle = handle_of(spare, &spare->obj[i]);
    current = spare;
    refreshed = 1;
    refreshed_at = now_ms();
    pthread_mutex_unlock(&lock);
    pthread_mutex_unlock(&io_lock);
}

static const object *find_object(CK_OBJECT_HANDLE h)
{
    size_t i;
    for (i = 0; i < current->count; i++)
        if (current->obj[i].handle == h)
            return &current->obj[i];
    return NULL;
}

/* An attribute of an object: 1 (its bytes in *p, *len), 0 (not one it has), -1 (never told: the key). */
static int attribute(const object *o, CK_ATTRIBUTE_TYPE type, const void **p, CK_ULONG *len)
{
    static const CK_BBOOL yes = CK_TRUE, no = CK_FALSE;
    static const CK_CERTIFICATE_TYPE x509 = CKC_X_509;
    static const CK_KEY_TYPE rsa = CKK_RSA, ec = CKK_EC;
    const unsigned char *a = current->arena;
#define GIVE(ptr, n) do { *p = (ptr); *len = (n); return 1; } while (0)
#define SPAN(sp) do { if (!(sp).len) return 0; GIVE(a + (sp).off, (sp).len); } while (0)
    switch (type) {
    case CKA_CLASS: GIVE(&o->cls, sizeof(o->cls));
    case CKA_TOKEN: GIVE(&yes, 1);
    case CKA_MODIFIABLE: GIVE(&no, 1);
    case CKA_LABEL: SPAN(o->label);
    case CKA_ID:
        if (!o->id[0])
            return 0;
        GIVE(o->id, strlen(o->id));
    case CKA_SUBJECT: SPAN(o->subject);
    default:
        break;
    }
    if (o->cls == CKO_CERTIFICATE) {
        switch (type) {
        case CKA_PRIVATE: GIVE(&no, 1);
        case CKA_CERTIFICATE_TYPE: GIVE(&x509, sizeof(x509));
        case CKA_VALUE: SPAN(o->value);
        case CKA_ISSUER: SPAN(o->issuer);
        case CKA_SERIAL_NUMBER: SPAN(o->serial);
        default: return 0;
        }
    }
    switch (type) {
    case CKA_PRIVATE: case CKA_SENSITIVE: case CKA_SIGN: case CKA_ALWAYS_SENSITIVE: case CKA_NEVER_EXTRACTABLE:
        GIVE(&yes, 1);
    case CKA_EXTRACTABLE: case CKA_DECRYPT: case CKA_UNWRAP: case CKA_DERIVE: case CKA_SIGN_RECOVER:
    case CKA_ALWAYS_AUTHENTICATE:
        GIVE(&no, 1);
    case CKA_KEY_TYPE:
        if (o->kind == KIND_RSA)
            GIVE(&rsa, sizeof(rsa));
        GIVE(&ec, sizeof(ec));
    case CKA_MODULUS: SPAN(o->modulus);
    case CKA_PUBLIC_EXPONENT: SPAN(o->exponent);
    case CKA_EC_PARAMS: SPAN(o->ec_params);
    case CKA_EC_POINT: SPAN(o->ec_point);
    case CKA_PRIVATE_EXPONENT: case CKA_PRIME_1: case CKA_PRIME_2: case CKA_EXPONENT_1: case CKA_EXPONENT_2:
    case CKA_COEFFICIENT: case CKA_VALUE:
        return -1;
    default:
        return 0;
    }
#undef GIVE
#undef SPAN
}

/* --- PKCS#11 ------------------------------------------------------------------------------------------------ */

static void pad(unsigned char *out, size_t n, const char *text)
{
    size_t k = strlen(text);
    memset(out, ' ', n);
    memcpy(out, text, k < n ? k : n);
}

#define CHECK_INIT() do { if (!initialized) return CKR_CRYPTOKI_NOT_INITIALIZED; } while (0)

static session *get_session(CK_SESSION_HANDLE h)
{
    if (h < 1 || h > SESSIONS_MAX || !sessions[h - 1].used)
        return NULL;
    return &sessions[h - 1];
}

static CK_RV m_initialize(void *args)
{
    CK_C_INITIALIZE_ARGS *a = args;
    CK_RV rv = CKR_OK;
    if (a != NULL && a->pReserved != NULL)
        return CKR_ARGUMENTS_BAD;
    if (a != NULL && !(a->flags & CKF_OS_LOCKING_OK) && a->CreateMutex != NULL)
        return CKR_CANT_LOCK;            /* (this module locks with the system's mutexes only) */
    pthread_mutex_lock(&lock);
    if (initialized)
        rv = CKR_CRYPTOKI_ALREADY_INITIALIZED;
    else {
        memset(sessions, 0, sizeof(sessions));
        refreshed = 0;
        initialized = 1;
    }
    pthread_mutex_unlock(&lock);
    return rv;
}

static CK_RV m_finalize(void *reserved)
{
    CHECK_INIT();
    if (reserved != NULL)
        return CKR_ARGUMENTS_BAD;
    pthread_mutex_lock(&lock);
    memset(sessions, 0, sizeof(sessions));
    initialized = 0;
    pthread_mutex_unlock(&lock);
    return CKR_OK;
}

static CK_RV m_get_info(CK_INFO *info)
{
    CHECK_INIT();
    if (info == NULL)
        return CKR_ARGUMENTS_BAD;
    memset(info, 0, sizeof(*info));
    info->cryptokiVersion.major = 2;
    info->cryptokiVersion.minor = 40;
    pad(info->manufacturerID, sizeof(info->manufacturerID), "OSYR");
    pad(info->libraryDescription, sizeof(info->libraryDescription), "OSYR vault");
    info->libraryVersion.major = 1;
    return CKR_OK;
}

/* Whether the token is there: the vault is unlocked and holds a certificate that can be used. A token that is not
 * there is how NSS learns that the list changed (a removable slot): its certificates are forgotten and read again. */
static int present(void)
{
    int yes;
    refresh();
    pthread_mutex_lock(&lock);
    yes = current->certs > 0;
    pthread_mutex_unlock(&lock);
    return yes;
}

static CK_RV m_get_slot_list(CK_BBOOL token_present, CK_SLOT_ID *list, CK_ULONG *count)
{
    CK_ULONG n;
    CHECK_INIT();
    if (count == NULL)
        return CKR_ARGUMENTS_BAD;
    n = !token_present || present() ? 1 : 0;
    if (list != NULL) {
        if (*count < n) {
            *count = n;
            return CKR_BUFFER_TOO_SMALL;
        }
        if (n)
            list[0] = SLOT_ID;
    }
    *count = n;
    return CKR_OK;
}

static CK_RV m_get_slot_info(CK_SLOT_ID slot, CK_SLOT_INFO *info)
{
    CHECK_INIT();
    if (slot != SLOT_ID)
        return CKR_SLOT_ID_INVALID;
    if (info == NULL)
        return CKR_ARGUMENTS_BAD;
    memset(info, 0, sizeof(*info));
    pad(info->slotDescription, sizeof(info->slotDescription), "OSYR vault");
    pad(info->manufacturerID, sizeof(info->manufacturerID), "OSYR");
    info->flags = CKF_REMOVABLE_DEVICE | (present() ? CKF_TOKEN_PRESENT : 0);
    return CKR_OK;
}

static CK_RV m_get_token_info(CK_SLOT_ID slot, CK_TOKEN_INFO *info)
{
    CHECK_INIT();
    if (slot != SLOT_ID)
        return CKR_SLOT_ID_INVALID;
    if (info == NULL)
        return CKR_ARGUMENTS_BAD;
    if (!present())
        return CKR_TOKEN_NOT_PRESENT;
    memset(info, 0, sizeof(*info));
    pad(info->label, sizeof(info->label), "OSYR vault");
    pad(info->manufacturerID, sizeof(info->manufacturerID), "OSYR");
    pad(info->model, sizeof(info->model), "vault");
    pad(info->serialNumber, sizeof(info->serialNumber), "1");
    info->flags = CKF_TOKEN_INITIALIZED | CKF_WRITE_PROTECTED;   /* (no PIN: the vault's window is the yes) */
    info->ulMaxSessionCount = SESSIONS_MAX;
    info->ulSessionCount = CK_UNAVAILABLE_INFORMATION;
    info->ulMaxRwSessionCount = 0;
    info->ulRwSessionCount = 0;
    info->ulTotalPublicMemory = info->ulFreePublicMemory = CK_UNAVAILABLE_INFORMATION;
    info->ulTotalPrivateMemory = info->ulFreePrivateMemory = CK_UNAVAILABLE_INFORMATION;
    pad(info->utcTime, sizeof(info->utcTime), "");
    return CKR_OK;
}

static const CK_MECHANISM_TYPE mechanisms[] = { CKM_RSA_PKCS, CKM_RSA_PKCS_PSS, CKM_ECDSA };
#define MECHANISMS (sizeof(mechanisms) / sizeof(mechanisms[0]))

static CK_RV m_get_mechanism_list(CK_SLOT_ID slot, CK_MECHANISM_TYPE *list, CK_ULONG *count)
{
    CHECK_INIT();
    if (slot != SLOT_ID)
        return CKR_SLOT_ID_INVALID;
    if (count == NULL)
        return CKR_ARGUMENTS_BAD;
    if (list != NULL) {
        if (*count < MECHANISMS) {
            *count = MECHANISMS;
            return CKR_BUFFER_TOO_SMALL;
        }
        memcpy(list, mechanisms, sizeof(mechanisms));
    }
    *count = MECHANISMS;
    return CKR_OK;
}

static CK_RV m_get_mechanism_info(CK_SLOT_ID slot, CK_MECHANISM_TYPE type, CK_MECHANISM_INFO *info)
{
    CHECK_INIT();
    if (slot != SLOT_ID)
        return CKR_SLOT_ID_INVALID;
    if (info == NULL)
        return CKR_ARGUMENTS_BAD;
    info->flags = CKF_SIGN;
    switch (type) {
    case CKM_RSA_PKCS:
    case CKM_RSA_PKCS_PSS:
        info->ulMinKeySize = 1024;
        info->ulMaxKeySize = 8192;
        return CKR_OK;
    case CKM_ECDSA:
        info->ulMinKeySize = 256;
        info->ulMaxKeySize = 521;
        return CKR_OK;
    default:
        return CKR_MECHANISM_INVALID;
    }
}

static CK_RV m_open_session(CK_SLOT_ID slot, CK_FLAGS flags, void *app, CK_NOTIFY notify, CK_SESSION_HANDLE *out)
{
    size_t i;
    CK_RV rv = CKR_SESSION_COUNT;
    (void)app;
    (void)notify;
    CHECK_INIT();
    if (slot != SLOT_ID)
        return CKR_SLOT_ID_INVALID;
    if (!(flags & CKF_SERIAL_SESSION))
        return CKR_SESSION_PARALLEL_NOT_SUPPORTED;
    if (flags & CKF_RW_SESSION)
        return CKR_TOKEN_WRITE_PROTECTED;
    if (out == NULL)
        return CKR_ARGUMENTS_BAD;
    pthread_mutex_lock(&lock);
    for (i = 0; i < SESSIONS_MAX; i++) {
        if (!sessions[i].used) {
            memset(&sessions[i], 0, sizeof(sessions[i]));
            sessions[i].used = 1;
            *out = i + 1;
            rv = CKR_OK;
            break;
        }
    }
    pthread_mutex_unlock(&lock);
    return rv;
}

static CK_RV m_close_session(CK_SESSION_HANDLE h)
{
    session *s;
    CK_RV rv = CKR_SESSION_HANDLE_INVALID;
    CHECK_INIT();
    pthread_mutex_lock(&lock);
    s = get_session(h);
    if (s != NULL) {
        s->used = 0;
        rv = CKR_OK;
    }
    pthread_mutex_unlock(&lock);
    return rv;
}

static CK_RV m_close_all_sessions(CK_SLOT_ID slot)
{
    CHECK_INIT();
    if (slot != SLOT_ID)
        return CKR_SLOT_ID_INVALID;
    pthread_mutex_lock(&lock);
    memset(sessions, 0, sizeof(sessions));
    pthread_mutex_unlock(&lock);
    return CKR_OK;
}

static CK_RV m_get_session_info(CK_SESSION_HANDLE h, CK_SESSION_INFO *info)
{
    CK_RV rv = CKR_SESSION_HANDLE_INVALID;
    CHECK_INIT();
    if (info == NULL)
        return CKR_ARGUMENTS_BAD;
    pthread_mutex_lock(&lock);
    if (get_session(h) != NULL) {
        memset(info, 0, sizeof(*info));
        info->slotID = SLOT_ID;
        info->state = CKS_RO_PUBLIC_SESSION;
        info->flags = CKF_SERIAL_SESSION;
        rv = CKR_OK;
    }
    pthread_mutex_unlock(&lock);
    return rv;
}

static CK_RV m_get_attribute_value(CK_SESSION_HANDLE h, CK_OBJECT_HANDLE oh, CK_ATTRIBUTE *templ, CK_ULONG count)
{
    CK_RV rv = CKR_OK;
    const object *o;
    CK_ULONG i;
    CHECK_INIT();
    if (templ == NULL && count)
        return CKR_ARGUMENTS_BAD;
    pthread_mutex_lock(&lock);
    if (get_session(h) == NULL) {
        rv = CKR_SESSION_HANDLE_INVALID;
    } else if ((o = find_object(oh)) == NULL) {
        rv = CKR_OBJECT_HANDLE_INVALID;
    } else {
        for (i = 0; i < count; i++) {
            const void *p = NULL;
            CK_ULONG len = 0;
            int have = attribute(o, templ[i].type, &p, &len);
            if (have <= 0) {
                templ[i].ulValueLen = CK_UNAVAILABLE_INFORMATION;
                rv = have < 0 ? CKR_ATTRIBUTE_SENSITIVE : CKR_ATTRIBUTE_TYPE_INVALID;
            } else if (templ[i].pValue == NULL) {
                templ[i].ulValueLen = len;
            } else if (templ[i].ulValueLen < len) {
                templ[i].ulValueLen = CK_UNAVAILABLE_INFORMATION;
                rv = CKR_BUFFER_TOO_SMALL;
            } else {
                memcpy(templ[i].pValue, p, len);
                templ[i].ulValueLen = len;
            }
        }
    }
    pthread_mutex_unlock(&lock);
    return rv;
}

static int matches(const object *o, const CK_ATTRIBUTE *templ, CK_ULONG count)
{
    CK_ULONG i;
    for (i = 0; i < count; i++) {
        const void *p = NULL;
        CK_ULONG len = 0;
        if (attribute(o, templ[i].type, &p, &len) != 1 || len != templ[i].ulValueLen
            || (len && (templ[i].pValue == NULL || memcmp(p, templ[i].pValue, len) != 0)))
            return 0;
    }
    return 1;
}

static CK_RV m_find_objects_init(CK_SESSION_HANDLE h, CK_ATTRIBUTE *templ, CK_ULONG count)
{
    CK_RV rv = CKR_OK;
    session *s;
    size_t i;
    CHECK_INIT();
    if (templ == NULL && count)
        return CKR_ARGUMENTS_BAD;
    refresh();
    pthread_mutex_lock(&lock);
    s = get_session(h);
    if (s == NULL) {
        rv = CKR_SESSION_HANDLE_INVALID;
    } else if (s->finding) {
        rv = CKR_OPERATION_ACTIVE;
    } else {
        s->finding = 1;
        s->nfound = s->at = 0;
        for (i = 0; i < current->count; i++)
            if (matches(&current->obj[i], templ, count))
                s->found[s->nfound++] = current->obj[i].handle;
    }
    pthread_mutex_unlock(&lock);
    return rv;
}

static CK_RV m_find_objects(CK_SESSION_HANDLE h, CK_OBJECT_HANDLE *out, CK_ULONG max, CK_ULONG *count)
{
    CK_RV rv = CKR_OK;
    session *s;
    CK_ULONG n = 0;
    CHECK_INIT();
    if (count == NULL || (out == NULL && max))
        return CKR_ARGUMENTS_BAD;
    pthread_mutex_lock(&lock);
    s = get_session(h);
    if (s == NULL) {
        rv = CKR_SESSION_HANDLE_INVALID;
    } else if (!s->finding) {
        rv = CKR_OPERATION_NOT_INITIALIZED;
    } else {
        while (n < max && s->at < s->nfound)
            out[n++] = s->found[s->at++];
        *count = n;
    }
    pthread_mutex_unlock(&lock);
    return rv;
}

static CK_RV m_find_objects_final(CK_SESSION_HANDLE h)
{
    CK_RV rv = CKR_OK;
    session *s;
    CHECK_INIT();
    pthread_mutex_lock(&lock);
    s = get_session(h);
    if (s == NULL)
        rv = CKR_SESSION_HANDLE_INVALID;
    else if (!s->finding)
        rv = CKR_OPERATION_NOT_INITIALIZED;
    else
        s->finding = 0;
    pthread_mutex_unlock(&lock);
    return rv;
}

/* What a mechanism asks of a key: the way's name, and for PSS the digest length its parameters give. */
static CK_RV way(const CK_MECHANISM *m, int kind, char *how, size_t *digest_len)
{
    *digest_len = 0;
    if (m->mechanism == CKM_RSA_PKCS) {
        if (kind != KIND_RSA)
            return CKR_KEY_TYPE_INCONSISTENT;
        if (m->pParameter != NULL || m->ulParameterLen)
            return CKR_MECHANISM_PARAM_INVALID;
        memcpy(how, "rsa-pkcs1", 10);
        return CKR_OK;
    }
    if (m->mechanism == CKM_RSA_PKCS_PSS) {
        const CK_RSA_PKCS_PSS_PARAMS *p = m->pParameter;
        CK_MECHANISM_TYPE hash;
        CK_RSA_PKCS_MGF_TYPE mgf;
        size_t n;
        if (kind != KIND_RSA)
            return CKR_KEY_TYPE_INCONSISTENT;
        if (p == NULL || m->ulParameterLen != sizeof(*p))
            return CKR_MECHANISM_PARAM_INVALID;
        hash = p->hashAlg;
        mgf = p->mgf;
        if (hash == CKM_SHA256 && mgf == CKG_MGF1_SHA256)
            n = 32;
        else if (hash == CKM_SHA384 && mgf == CKG_MGF1_SHA384)
            n = 48;
        else if (hash == CKM_SHA512 && mgf == CKG_MGF1_SHA512)
            n = 64;
        else
            return CKR_MECHANISM_PARAM_INVALID;
        if (p->sLen != n)
            return CKR_MECHANISM_PARAM_INVALID;
        *digest_len = n;
        memcpy(how, "rsa-pss", 8);
        return CKR_OK;
    }
    if (m->mechanism == CKM_ECDSA) {
        if (kind != KIND_EC)
            return CKR_KEY_TYPE_INCONSISTENT;
        if (m->pParameter != NULL || m->ulParameterLen)
            return CKR_MECHANISM_PARAM_INVALID;
        memcpy(how, "ecdsa", 6);
        return CKR_OK;
    }
    return CKR_MECHANISM_INVALID;
}

static CK_RV m_sign_init(CK_SESSION_HANDLE h, CK_MECHANISM *m, CK_OBJECT_HANDLE key)
{
    CK_RV rv;
    session *s;
    const object *o;
    CHECK_INIT();
    if (m == NULL)
        return CKR_ARGUMENTS_BAD;
    refresh();
    pthread_mutex_lock(&lock);
    s = get_session(h);
    if (s == NULL) {
        rv = CKR_SESSION_HANDLE_INVALID;
    } else if (s->signing) {
        rv = CKR_OPERATION_ACTIVE;
    } else if ((o = find_object(key)) == NULL || o->cls != CKO_PRIVATE_KEY) {
        rv = CKR_KEY_HANDLE_INVALID;
    } else {
        rv = way(m, o->kind, s->how, &s->digest_len);
        if (rv == CKR_OK) {
            s->signing = 1;
            s->kind = o->kind;
            memcpy(s->id, o->id, sizeof(s->id));
            s->sig_len = o->sig_len;
        }
    }
    pthread_mutex_unlock(&lock);
    return rv;
}

static size_t base64(const unsigned char *in, size_t n, char *out)
{
    static const char a[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    size_t i, k = 0;
    for (i = 0; i < n; i += 3) {
        uint32_t v = (uint32_t)in[i] << 16;
        if (i + 1 < n)
            v |= (uint32_t)in[i + 1] << 8;
        if (i + 2 < n)
            v |= in[i + 2];
        out[k++] = a[v >> 18];
        out[k++] = a[(v >> 12) & 63];
        out[k++] = i + 1 < n ? a[(v >> 6) & 63] : '=';
        out[k++] = i + 2 < n ? a[v & 63] : '=';
    }
    out[k] = '\0';
    return k;
}

static CK_RV m_sign(CK_SESSION_HANDLE h, CK_BYTE *data, CK_ULONG data_len, CK_BYTE *sig, CK_ULONG *sig_len)
{
    session *s;
    char id[ID_MAX + 1], how[12], b64[(DATA_MAX + 2) / 3 * 4 + 1], line[512];
    char answer[2 * SIG_MAX + 512];
    unsigned char made[SIG_MAX];
    size_t expect, n = 0;
    long got;
    int declined = 0;
    CK_RV rv = CKR_OK;

    CHECK_INIT();
    if (sig_len == NULL)
        return CKR_ARGUMENTS_BAD;
    pthread_mutex_lock(&lock);
    s = get_session(h);
    if (s == NULL) {
        rv = CKR_SESSION_HANDLE_INVALID;
    } else if (!s->signing) {
        rv = CKR_OPERATION_NOT_INITIALIZED;
    } else if (sig == NULL) {
        *sig_len = s->sig_len;
    } else if (*sig_len < s->sig_len) {
        *sig_len = s->sig_len;
        rv = CKR_BUFFER_TOO_SMALL;
    } else {
        s->signing = 0;                  /* (the operation ends here, whatever happens) */
        expect = s->sig_len;
        memcpy(id, s->id, sizeof(id));
        memcpy(how, s->how, sizeof(how));
        if (data == NULL || data_len == 0 || data_len > DATA_MAX)
            rv = CKR_DATA_LEN_RANGE;
        else if (s->digest_len && data_len != s->digest_len)
            rv = CKR_DATA_LEN_RANGE;
        else
            goto ask;
    }
    pthread_mutex_unlock(&lock);
    return rv;
ask:
    pthread_mutex_unlock(&lock);
    base64(data, data_len, b64);
    append(line, sizeof(line), &n, "\"op\": \"certificate-sign\", \"id\": \"");
    append(line, sizeof(line), &n, id);   /* (hex letters only: checked when the list was read) */
    append(line, sizeof(line), &n, "\", \"how\": \"");
    append(line, sizeof(line), &n, how);
    append(line, sizeof(line), &n, "\", \"digest\": \"");
    append(line, sizeof(line), &n, b64);
    append(line, sizeof(line), &n, "\"}\n");
    got = ask_vault(line, n, answer, sizeof(answer), SIGN_TIMEOUT_MS);
    if (got < 0)
        return CKR_DEVICE_ERROR;
    got = parse_signature(answer, (size_t)got, made, sizeof(made), &declined);
    if (got < 0)
        return declined ? CKR_FUNCTION_REJECTED : CKR_FUNCTION_FAILED;
    if ((size_t)got != expect)
        return CKR_DEVICE_ERROR;
    memcpy(sig, made, (size_t)got);
    *sig_len = (CK_ULONG)got;
    return CKR_OK;
}

static CK_RV m_wait_for_slot_event(CK_FLAGS flags, CK_SLOT_ID *slot, void *reserved)
{
    (void)slot;
    (void)reserved;
    CHECK_INIT();
    return flags & CKF_DONT_BLOCK ? CKR_NO_EVENT : CKR_FUNCTION_NOT_SUPPORTED;
}

/* --- What a read-only signing token does not do ------------------------------------------------------------- */

#define NO(name, args) static CK_RV name args { return CKR_FUNCTION_NOT_SUPPORTED; }
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-parameter"
NO(n_init_token, (CK_SLOT_ID a, CK_UTF8CHAR *b, CK_ULONG c, CK_UTF8CHAR *d))
NO(n_init_pin, (CK_SESSION_HANDLE a, CK_UTF8CHAR *b, CK_ULONG c))
NO(n_set_pin, (CK_SESSION_HANDLE a, CK_UTF8CHAR *b, CK_ULONG c, CK_UTF8CHAR *d, CK_ULONG e))
NO(n_get_operation_state, (CK_SESSION_HANDLE a, CK_BYTE *b, CK_ULONG *c))
NO(n_set_operation_state, (CK_SESSION_HANDLE a, CK_BYTE *b, CK_ULONG c, CK_OBJECT_HANDLE d, CK_OBJECT_HANDLE e))
NO(n_login, (CK_SESSION_HANDLE a, CK_USER_TYPE b, CK_UTF8CHAR *c, CK_ULONG d))
NO(n_logout, (CK_SESSION_HANDLE a))
NO(n_create_object, (CK_SESSION_HANDLE a, CK_ATTRIBUTE *b, CK_ULONG c, CK_OBJECT_HANDLE *d))
NO(n_copy_object, (CK_SESSION_HANDLE a, CK_OBJECT_HANDLE b, CK_ATTRIBUTE *c, CK_ULONG d, CK_OBJECT_HANDLE *e))
NO(n_destroy_object, (CK_SESSION_HANDLE a, CK_OBJECT_HANDLE b))
NO(n_get_object_size, (CK_SESSION_HANDLE a, CK_OBJECT_HANDLE b, CK_ULONG *c))
NO(n_set_attribute_value, (CK_SESSION_HANDLE a, CK_OBJECT_HANDLE b, CK_ATTRIBUTE *c, CK_ULONG d))
NO(n_crypt_init, (CK_SESSION_HANDLE a, CK_MECHANISM *b, CK_OBJECT_HANDLE c))
NO(n_crypt, (CK_SESSION_HANDLE a, CK_BYTE *b, CK_ULONG c, CK_BYTE *d, CK_ULONG *e))
NO(n_crypt_final, (CK_SESSION_HANDLE a, CK_BYTE *b, CK_ULONG *c))
NO(n_digest_init, (CK_SESSION_HANDLE a, CK_MECHANISM *b))
NO(n_update, (CK_SESSION_HANDLE a, CK_BYTE *b, CK_ULONG c))
NO(n_digest_key, (CK_SESSION_HANDLE a, CK_OBJECT_HANDLE b))
NO(n_verify, (CK_SESSION_HANDLE a, CK_BYTE *b, CK_ULONG c, CK_BYTE *d, CK_ULONG e))
NO(n_generate_key, (CK_SESSION_HANDLE a, CK_MECHANISM *b, CK_ATTRIBUTE *c, CK_ULONG d, CK_OBJECT_HANDLE *e))
NO(n_generate_key_pair, (CK_SESSION_HANDLE a, CK_MECHANISM *b, CK_ATTRIBUTE *c, CK_ULONG d, CK_ATTRIBUTE *e,
                         CK_ULONG f, CK_OBJECT_HANDLE *g, CK_OBJECT_HANDLE *h))
NO(n_wrap_key, (CK_SESSION_HANDLE a, CK_MECHANISM *b, CK_OBJECT_HANDLE c, CK_OBJECT_HANDLE d, CK_BYTE *e,
                CK_ULONG *f))
NO(n_unwrap_key, (CK_SESSION_HANDLE a, CK_MECHANISM *b, CK_OBJECT_HANDLE c, CK_BYTE *d, CK_ULONG e,
                  CK_ATTRIBUTE *f, CK_ULONG g, CK_OBJECT_HANDLE *h))
NO(n_derive_key, (CK_SESSION_HANDLE a, CK_MECHANISM *b, CK_OBJECT_HANDLE c, CK_ATTRIBUTE *d, CK_ULONG e,
                  CK_OBJECT_HANDLE *f))
NO(n_random, (CK_SESSION_HANDLE a, CK_BYTE *b, CK_ULONG c))
NO(n_parallel, (CK_SESSION_HANDLE a))
#pragma GCC diagnostic pop

static CK_FUNCTION_LIST functions = {
    .version = { 2, 40 },
    .C_Initialize = m_initialize,
    .C_Finalize = m_finalize,
    .C_GetInfo = m_get_info,
    .C_GetFunctionList = C_GetFunctionList,
    .C_GetSlotList = m_get_slot_list,
    .C_GetSlotInfo = m_get_slot_info,
    .C_GetTokenInfo = m_get_token_info,
    .C_GetMechanismList = m_get_mechanism_list,
    .C_GetMechanismInfo = m_get_mechanism_info,
    .C_InitToken = n_init_token,
    .C_InitPIN = n_init_pin,
    .C_SetPIN = n_set_pin,
    .C_OpenSession = m_open_session,
    .C_CloseSession = m_close_session,
    .C_CloseAllSessions = m_close_all_sessions,
    .C_GetSessionInfo = m_get_session_info,
    .C_GetOperationState = n_get_operation_state,
    .C_SetOperationState = n_set_operation_state,
    .C_Login = n_login,
    .C_Logout = n_logout,
    .C_CreateObject = n_create_object,
    .C_CopyObject = n_copy_object,
    .C_DestroyObject = n_destroy_object,
    .C_GetObjectSize = n_get_object_size,
    .C_GetAttributeValue = m_get_attribute_value,
    .C_SetAttributeValue = n_set_attribute_value,
    .C_FindObjectsInit = m_find_objects_init,
    .C_FindObjects = m_find_objects,
    .C_FindObjectsFinal = m_find_objects_final,
    .C_EncryptInit = n_crypt_init,
    .C_Encrypt = n_crypt,
    .C_EncryptUpdate = n_crypt,
    .C_EncryptFinal = n_crypt_final,
    .C_DecryptInit = n_crypt_init,
    .C_Decrypt = n_crypt,
    .C_DecryptUpdate = n_crypt,
    .C_DecryptFinal = n_crypt_final,
    .C_DigestInit = n_digest_init,
    .C_Digest = n_crypt,
    .C_DigestUpdate = n_update,
    .C_DigestKey = n_digest_key,
    .C_DigestFinal = n_crypt_final,
    .C_SignInit = m_sign_init,
    .C_Sign = m_sign,
    .C_SignUpdate = n_update,
    .C_SignFinal = n_crypt_final,
    .C_SignRecoverInit = n_crypt_init,
    .C_SignRecover = n_crypt,
    .C_VerifyInit = n_crypt_init,
    .C_Verify = n_verify,
    .C_VerifyUpdate = n_update,
    .C_VerifyFinal = n_update,
    .C_VerifyRecoverInit = n_crypt_init,
    .C_VerifyRecover = n_crypt,
    .C_DigestEncryptUpdate = n_crypt,
    .C_DecryptDigestUpdate = n_crypt,
    .C_SignEncryptUpdate = n_crypt,
    .C_DecryptVerifyUpdate = n_crypt,
    .C_GenerateKey = n_generate_key,
    .C_GenerateKeyPair = n_generate_key_pair,
    .C_WrapKey = n_wrap_key,
    .C_UnwrapKey = n_unwrap_key,
    .C_DeriveKey = n_derive_key,
    .C_SeedRandom = n_random,
    .C_GenerateRandom = n_random,
    .C_GetFunctionStatus = n_parallel,
    .C_CancelFunction = n_parallel,
    .C_WaitForSlotEvent = m_wait_for_slot_event,
};

__attribute__((visibility("default")))
CK_RV C_GetFunctionList(CK_FUNCTION_LIST **out)
{
    if (out == NULL)
        return CKR_ARGUMENTS_BAD;
    *out = &functions;
    return CKR_OK;
}
