/* Tests of policy.c on the build machine: cc -o test_policy test_policy.c policy.c && ./test_policy */
#include "policy.h"

#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

static int failed, total;

#define CHECK(cond, what) do { total++; if (!(cond)) { failed++; printf("FAIL %s\n", what); } } while (0)

/* The web process in WebKit's sandbox: bubblewrap with a PID namespace of its own (--unshare-pid, as WebKit runs
 * it), from where this program (main's --peer) connects to a listener outside, as the extension does to the link.
 * 1 the check took the link as this user's, 0 it did not, -1 no bubblewrap here (the case is skipped). */
static int peer_from_own_pid_namespace(void)
{
    char path[] = "/tmp/falken-peer-XXXXXX";
    if (!mkdtemp(path))
        return -1;
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    snprintf(addr.sun_path, sizeof addr.sun_path, "%s/link.sock", path);
    int ls = socket(AF_UNIX, SOCK_STREAM, 0);
    if (ls < 0 || bind(ls, (struct sockaddr *) &addr, sizeof addr) || listen(ls, 1)) {
        rmdir(path);
        return -1;
    }
    char self[4096];
    ssize_t n = readlink("/proc/self/exe", self, sizeof self - 1);
    pid_t child = n > 0 ? fork() : -1;
    if (child == 0) {
        self[n] = 0;
        int null = open("/dev/null", O_WRONLY);
        if (null >= 0)
            dup2(null, 2);
        execlp("bwrap", "bwrap", "--dev-bind", "/", "/", "--unshare-pid", "--", self, "--peer", addr.sun_path,
               (char *) NULL);
        _exit(3);
    }
    /* (the connection waits in the backlog: accepted after, so a child that failed cannot block the test) */
    int st = 0;
    if (child > 0)
        waitpid(child, &st, 0);
    fcntl(ls, F_SETFL, O_NONBLOCK);
    int c = accept(ls, NULL, NULL);
    if (c >= 0)
        close(c);
    close(ls);
    unlink(addr.sun_path);
    rmdir(path);
    if (child < 0 || !WIFEXITED(st) || WEXITSTATUS(st) >= 2)
        return -1;
    return WEXITSTATUS(st) == 0;
}

/* --peer PATH, inside bubblewrap: 0 the link at PATH is this user's, 1 it is not, 2 the pid namespace is not
 * there (or no connection) */
static int peer(const char *path)
{
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    snprintf(addr.sun_path, sizeof addr.sun_path, "%s", path);
    struct ucred cred;
    socklen_t len = sizeof cred;
    int c = socket(AF_UNIX, SOCK_STREAM, 0);
    if (c < 0 || connect(c, (struct sockaddr *) &addr, sizeof addr)
        || getsockopt(c, SOL_SOCKET, SO_PEERCRED, &cred, &len) || cred.pid != 0)
        return 2; /* (seen from a namespace of its own, the listener's pid is 0: otherwise this tests nothing) */
    return falken_link_peer_ok(c) ? 0 : 1;
}

int main(int argc, char **argv)
{
    if (argc == 3 && !strcmp(argv[1], "--peer"))
        return peer(argv[2]);
    /* Refused: what only the person types */
    CHECK(falken_sensitive("password", NULL, "x", NULL, NULL, NULL, NULL, NULL), "type password");
    CHECK(falken_sensitive("PASSWORD", NULL, NULL, NULL, NULL, NULL, NULL, NULL), "type in capitals");
    CHECK(falken_sensitive("text", "one-time-code", NULL, NULL, NULL, NULL, NULL, NULL), "autocomplete one-time-code");
    CHECK(falken_sensitive("text", "section-a billing cc-number", NULL, NULL, NULL, NULL, NULL, NULL), "autocomplete cc-number");
    CHECK(falken_sensitive("text", "cc-csc", NULL, NULL, NULL, NULL, NULL, NULL), "autocomplete cc-csc");
    CHECK(falken_sensitive("text", "current-password", NULL, NULL, NULL, NULL, NULL, NULL), "autocomplete current-password");
    CHECK(falken_sensitive("text", NULL, "otp", NULL, NULL, NULL, NULL, NULL), "name otp");
    CHECK(falken_sensitive("text", NULL, "otpCode", NULL, NULL, NULL, NULL, NULL), "name otpCode");
    CHECK(falken_sensitive("tel", NULL, "user[otp_code]", NULL, NULL, NULL, NULL, NULL), "name user[otp_code]");
    CHECK(falken_sensitive("text", NULL, NULL, "card-cvc", NULL, NULL, NULL, NULL), "id card-cvc");
    CHECK(falken_sensitive("text", NULL, "cvv2", NULL, NULL, NULL, NULL, NULL), "name cvv2");
    CHECK(falken_sensitive("text", NULL, "cardNumber", NULL, NULL, NULL, NULL, NULL), "name cardNumber");
    CHECK(falken_sensitive("text", NULL, NULL, NULL, "Card number", NULL, NULL, NULL), "placeholder Card number");
    CHECK(falken_sensitive("text", NULL, NULL, NULL, NULL, "Número de tarjeta", NULL, NULL), "label Número de tarjeta");
    CHECK(falken_sensitive("text", NULL, NULL, NULL, NULL, "Contraseña", NULL, NULL), "label Contraseña");
    CHECK(falken_sensitive("text", NULL, NULL, NULL, NULL, "Código de verificación", NULL, NULL), "label Código de verificación");
    CHECK(falken_sensitive("text", NULL, NULL, NULL, "Mot de passe", NULL, NULL, NULL), "Mot de passe");
    CHECK(falken_sensitive("text", NULL, "Kennwort", NULL, NULL, NULL, NULL, NULL), "Kennwort");
    CHECK(falken_sensitive("text", NULL, "pin", NULL, NULL, NULL, NULL, NULL), "name pin");
    CHECK(falken_sensitive("text", NULL, "iban", NULL, NULL, NULL, NULL, NULL), "name iban");
    CHECK(falken_sensitive("text", NULL, NULL, NULL, NULL, "One-time code", NULL, NULL), "label One-time code");
    CHECK(falken_sensitive("text", NULL, NULL, NULL, NULL, "Security code (3 digits)", NULL, NULL), "label security code");
    /* Written by the assistant: ordinary fields */
    CHECK(!falken_sensitive("text", NULL, "q", "search", "Search", NULL, NULL, NULL), "search box");
    CHECK(!falken_sensitive("email", "email", "email", NULL, "you@example.org", "Email", NULL, NULL), "email");
    CHECK(!falken_sensitive("text", "postal-code", "zip", NULL, "Postal code", NULL, NULL, NULL), "postal code");
    CHECK(!falken_sensitive("text", NULL, "promo", NULL, "Promo code", NULL, NULL, NULL), "promo code");
    CHECK(!falken_sensitive("text", NULL, "footprint", NULL, NULL, NULL, NULL, NULL), "footprint is not otp");
    CHECK(!falken_sensitive("text", NULL, "spinner", NULL, "Shipping", NULL, NULL, NULL), "spinner is not pin");
    CHECK(!falken_sensitive("text", "name", "fullname", NULL, NULL, "Name", NULL, NULL), "name");
    CHECK(!falken_sensitive(NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL), "nothing said");
    CHECK(!falken_sensitive("text", NULL, "kw", NULL, "Palabra clave", NULL, NULL, NULL), "a keyword search");
    CHECK(falken_sensitive("text", NULL, NULL, NULL, NULL, "Clave de acceso", NULL, NULL), "clave de acceso");
    /* Payment fields */
    CHECK(falken_card("text", "cc-name", NULL, NULL, NULL, NULL, NULL, NULL), "card cc-name");
    CHECK(falken_card("text", NULL, NULL, NULL, NULL, "Name on card", NULL, NULL), "card name on card");
    CHECK(falken_card("text", NULL, "IBAN", NULL, NULL, NULL, NULL, NULL), "card iban");
    CHECK(!falken_card("text", "email", "email", NULL, NULL, "Email", NULL, NULL), "not a card");
    CHECK(!falken_card("password", NULL, "password", NULL, NULL, NULL, NULL, NULL), "a password is not a card");
    /* Cards: the secrets are sensitive, the holder and the expiry are card fields only */
#define S(t, ac, nm, id, ph, lb, im, ml) falken_sensitive(t, ac, nm, id, ph, lb, im, ml)
#define C(t, ac, nm, id, ph, lb, im, ml) falken_card(t, ac, nm, id, ph, lb, im, ml)
    CHECK(S("text", "cc-number", NULL, NULL, NULL, NULL, NULL, NULL), "cc-number");
    CHECK(S("text", "cc-csc", NULL, NULL, NULL, NULL, NULL, NULL), "cc-csc");
    CHECK(S("text", "cc-type", NULL, NULL, NULL, NULL, NULL, NULL), "cc-type");
    CHECK(S("text", NULL, "cardno", NULL, NULL, NULL, NULL, NULL), "name cardno");
    CHECK(S("text", NULL, "delatarjeta", NULL, NULL, NULL, NULL, NULL), "delatarjeta");
    CHECK(S("text", NULL, NULL, NULL, NULL, "Número de tarjeta", NULL, NULL), "Número de tarjeta");
    CHECK(S("text", NULL, NULL, NULL, NULL, "Numéro de carte", NULL, NULL), "Numéro de carte");
    CHECK(S("text", NULL, NULL, NULL, NULL, "Carta di credito", NULL, NULL), "Carta di credito");
    CHECK(S("text", NULL, NULL, NULL, NULL, "PAN", NULL, NULL), "PAN");
    CHECK(S("text", NULL, NULL, NULL, NULL, "Card", NULL, NULL), "Card");
    CHECK(S("text", NULL, NULL, NULL, NULL, "Tarjeta", NULL, NULL), "Tarjeta alone");
    CHECK(C("text", NULL, NULL, NULL, NULL, "Tarjeta", NULL, NULL), "Tarjeta alone is card");
    CHECK(C("text", NULL, NULL, NULL, NULL, "Carte", NULL, NULL), "Carte is card");
    CHECK(!S("text", "cc-name", NULL, NULL, NULL, NULL, NULL, NULL), "cc-name not sensitive");
    CHECK(C("text", "cc-name", NULL, NULL, NULL, NULL, NULL, NULL), "cc-name is card");
    CHECK(!S("text", "cc-given-name", NULL, NULL, NULL, NULL, NULL, NULL), "cc-given-name not sensitive");
    CHECK(!S("text", "cc-family-name", NULL, NULL, NULL, NULL, NULL, NULL), "cc-family-name not sensitive");
    CHECK(!S("text", "cc-exp", NULL, NULL, NULL, NULL, NULL, NULL), "cc-exp not sensitive");
    CHECK(!S("text", "cc-exp-month", NULL, NULL, NULL, NULL, NULL, NULL), "cc-exp-month not sensitive");
    CHECK(!S("text", "cc-exp-year", NULL, NULL, NULL, NULL, NULL, NULL), "cc-exp-year not sensitive");
    CHECK(C("text", "cc-exp", NULL, NULL, NULL, NULL, NULL, NULL), "cc-exp is card");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Name on card", NULL, NULL), "Name on card not sensitive");
    CHECK(C("text", NULL, NULL, NULL, NULL, "Name on card", NULL, NULL), "Name on card is card");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Cardholder", NULL, NULL), "Cardholder not sensitive");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Titular de la tarjeta", NULL, NULL), "titular not sensitive");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Nom du titulaire", NULL, NULL), "nom du titulaire");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Karteninhaber", NULL, NULL), "Karteninhaber");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Expiry date", NULL, NULL), "Expiry date");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Card expiration", NULL, NULL), "Card expiration");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Fecha de caducidad", NULL, NULL), "caducidad");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Vencimiento", NULL, NULL), "vencimiento");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Date d'expiration", NULL, NULL), "date d'expiration");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Gültig bis", NULL, NULL), "gültig bis");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Ablaufdatum", NULL, NULL), "Ablaufdatum");
    CHECK(C("text", NULL, NULL, NULL, NULL, "Ablaufdatum", NULL, NULL), "Ablaufdatum is card");
    CHECK(S("text", "cc-name", "cvv", NULL, NULL, NULL, NULL, NULL), "a secret beats cc-name");
    /* Words that only contain the card words */
    CHECK(!S("text", NULL, "spinner", NULL, NULL, "Spinner", NULL, NULL), "spinner");
    CHECK(!S("text", NULL, "pancake", NULL, NULL, "Pancake", NULL, NULL), "pancake");
    CHECK(!S("text", NULL, "discard", NULL, NULL, "Discard", NULL, NULL), "discard");
    CHECK(!S("text", NULL, "cardigan", NULL, NULL, "Cardigan", NULL, NULL), "cardigan");
    CHECK(!C("text", NULL, "cardigan", NULL, NULL, "Pancake spinner discard", NULL, NULL), "not card words");
    CHECK(!S("text", NULL, "q", NULL, "Search the shop", "Search", "search", "100"), "a plain search box");
    /* Codes */
    CHECK(S("text", NULL, "code", NULL, NULL, NULL, "numeric", NULL), "code numeric");
    CHECK(S("text", NULL, "code", NULL, NULL, NULL, "NUMERIC", NULL), "code NUMERIC");
    CHECK(S("text", NULL, "code", NULL, NULL, NULL, NULL, "6"), "code maxlength 6");
    CHECK(S("text", NULL, NULL, NULL, NULL, "Código", NULL, "6"), "Código maxlength 6");
    CHECK(S("text", NULL, "token", NULL, NULL, NULL, NULL, "8"), "token maxlength 8");
    CHECK(S("text", NULL, NULL, "userCode", NULL, NULL, NULL, "4"), "userCode maxlength 4");
    CHECK(S("text", NULL, NULL, NULL, NULL, "Codice", "numeric", NULL), "Codice numeric");
    CHECK(S("text", NULL, NULL, NULL, NULL, "Clave", NULL, "6"), "Clave maxlength 6");
    CHECK(!S("text", NULL, "code", NULL, NULL, NULL, NULL, "9"), "code maxlength 9");
    CHECK(!S("text", NULL, "code", NULL, NULL, NULL, NULL, "0"), "code maxlength 0");
    CHECK(!S("text", NULL, "code", NULL, NULL, NULL, NULL, ""), "code maxlength empty");
    CHECK(!S("text", NULL, "code", NULL, NULL, NULL, NULL, "6x"), "code maxlength junk");
    CHECK(!S("text", NULL, "code", NULL, NULL, NULL, NULL, "-6"), "code maxlength negative");
    CHECK(!S("text", NULL, "code", NULL, NULL, NULL, NULL, "99999999999999999999"), "code maxlength huge");
    CHECK(!S("textarea", NULL, "code", NULL, NULL, "Code", NULL, "5000"), "Code textarea maxlength 5000");
    CHECK(!S("textarea", NULL, "code", NULL, NULL, "Code", NULL, NULL), "Code textarea");
    CHECK(!S("text", NULL, "code", NULL, NULL, NULL, "text", NULL), "code inputmode text");
    for (int i = 0; i < 6; i++)
        CHECK(S("text", NULL, "d", NULL, NULL, NULL, "numeric", "1"), "digit box 1 numeric");
    CHECK(S("text", NULL, "digit3", NULL, NULL, NULL, "numeric", "1"), "digit box named digit3");
    CHECK(S("number", NULL, "d", NULL, NULL, NULL, NULL, "1"), "digit box number");
    CHECK(S("tel", NULL, "d", NULL, NULL, NULL, NULL, "1"), "digit box tel");
    CHECK(S("text", NULL, "d", NULL, NULL, NULL, "numeric", "2"), "box of 2");
    CHECK(!S("text", NULL, "d", NULL, NULL, NULL, NULL, "1"), "box of 1 as text, no inputmode");
    CHECK(!S("text", NULL, "d", NULL, NULL, NULL, "numeric", "3"), "no code word, 3 digits");
    /* Exclusions */
    CHECK(!S("text", NULL, "code", NULL, "Postal code", NULL, "numeric", "5"), "postal code");
    CHECK(!S("text", "postal-code", "code", NULL, NULL, NULL, "numeric", "5"), "autocomplete postal-code");
    CHECK(!S("text", NULL, "zip_code", NULL, NULL, NULL, "numeric", "5"), "zip code");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Código postal", "numeric", "5"), "código postal");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Code postal", "numeric", "5"), "code postal");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "PLZ", "numeric", "5"), "PLZ");
    CHECK(!S("text", NULL, "promo", NULL, NULL, "Promo code", NULL, "8"), "promo code maxlength 8");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Código de descuento", "numeric", "6"), "código de descuento");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Cupón", NULL, "6"), "cupón");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Gutschein code", NULL, "6"), "Gutschein");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Voucher code", NULL, "6"), "voucher");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Country code", "numeric", "3"), "Country code");
    CHECK(!S("tel", NULL, NULL, NULL, NULL, "Country code", NULL, "2"), "Country code, a box of 2");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Area code", "numeric", "3"), "Area code");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Dial code", "numeric", "4"), "Dial code");
    CHECK(!S("text", NULL, NULL, NULL, NULL, "Prefijo", "numeric", "3"), "Prefijo");
    CHECK(!S("text", "tel-country-code", "code", NULL, NULL, NULL, "numeric", "3"), "autocomplete tel-country-code");
    CHECK(!S("tel", "tel-area-code", NULL, NULL, NULL, NULL, NULL, "1"), "autocomplete tel-area-code");
    CHECK(S("text", "one-time-code", NULL, NULL, "Promo code", NULL, NULL, NULL), "one-time-code beats promo");
    CHECK(S("password", NULL, "zip", NULL, NULL, NULL, NULL, NULL), "password beats zip");
    CHECK(S("text", "cc-number", "zip", NULL, NULL, NULL, NULL, NULL), "cc-number beats zip");
    CHECK(S("text", NULL, "otp", NULL, "Promo", NULL, NULL, NULL), "otp beats promo");
    CHECK(S("text", NULL, NULL, NULL, NULL, "Postal code and password", NULL, NULL), "password beats postal");
    /* Long texts */
    {
        enum { LONG = 3000 };
        char *s = malloc(LONG + 16);
        memset(s, 'x', LONG);
        for (int i = 0; i < LONG; i += 7)
            s[i] = ' ';
        strcpy(s + LONG, " password");
        CHECK(S("text", NULL, NULL, NULL, NULL, s, NULL, NULL), "3000-char label ending in password");
        CHECK(S("text", NULL, s, NULL, NULL, NULL, NULL, NULL), "3000-char name ending in password");
        strcpy(s + LONG, " PIN");
        CHECK(S("text", NULL, NULL, NULL, NULL, s, NULL, NULL), "3000-char label ending in PIN (word)");
        strcpy(s + LONG, " a-b");
        CHECK(!S("text", NULL, NULL, NULL, NULL, s, NULL, NULL), "3000-char label, nothing");
        free(s);
    }
    {
        /* A part that falls across the edge of a window: every offset around it */
        enum { BIG = 20000 };
        char *s = malloc(BIG + 32);
        int ok = 1;
        for (int at = 8150; at < 8230; at++) {
            memset(s, 'x', BIG);
            memcpy(s + at, "password", 8);
            s[BIG] = '\0';
            if (!S("text", NULL, NULL, NULL, NULL, s, NULL, NULL))
                ok = 0;
            memset(s, 'x', BIG);
            memcpy(s + at, "Numero de tarjeta", 17);
            if (!S("text", NULL, NULL, NULL, NULL, s, NULL, NULL))
                ok = 0;
        }
        CHECK(ok, "a part across a window edge is found");
        memset(s, 'x', BIG);
        s[BIG] = '\0';
        CHECK(!S("text", NULL, NULL, NULL, NULL, s, NULL, NULL), "20000 x");
        /* 100 000 characters of mixed junk: no crash */
        memset(s, 'a', BIG);
        s[BIG - 1] = '\xc3';
        s[BIG] = '\0';
        CHECK(!S("text", NULL, NULL, NULL, NULL, s, NULL, NULL), "a cut UTF-8 letter at the end");
        free(s);
    }
    {
        /* A word of 100 letters does not hide the real word after it, and is not cut into a false word */
        char s[400];
        memset(s, 'a', 100);
        strcpy(s + 100, " pin");
        CHECK(S("text", NULL, NULL, NULL, NULL, s, NULL, NULL), "long word, then pin");
        memset(s, 'a', 100);
        strcpy(s + 100, "Pin");
        CHECK(S("text", NULL, NULL, NULL, NULL, s, NULL, NULL), "long word, camel case, Pin");
        memset(s, 'a', 63);
        strcpy(s + 63, "pin");
        CHECK(!S("text", NULL, NULL, NULL, NULL, s, NULL, NULL), "long glued word is not pin");
        memset(s, 'a', 100);
        strcpy(s + 100, " card");
        CHECK(C("text", NULL, NULL, NULL, NULL, s, NULL, NULL), "long word, then card");
    }
    /* Tabs and addresses */
    CHECK(falken_tab_name_ok("t12"), "tab t12");
    CHECK(!falken_tab_name_ok("../x"), "tab ../x");
    CHECK(!falken_tab_name_ok(""), "empty tab");
    CHECK(!falken_tab_name_ok(NULL), "no tab");
    CHECK(!falken_tab_name_ok("t1.x"), "tab with a dot");
    CHECK(falken_web_address("https://example.org/"), "https");
    CHECK(falken_web_address("HTTP://example.org/"), "http");
    CHECK(!falken_web_address("file:///etc/passwd"), "file");
    CHECK(!falken_web_address("javascript:alert(1)"), "javascript");
    CHECK(!falken_web_address(NULL), "null address");
    /* The link's end: only the user counts (seen from the sandbox, its pid is 0) */
    CHECK(falken_peer_uid_ok(0, 1000, 1000), "peer outside the PID namespace (pid 0), this user");
    CHECK(falken_peer_uid_ok(42, 1000, 1000), "peer pid 42, this user");
    CHECK(!falken_peer_uid_ok(42, 1001, 1000), "another user");
    CHECK(!falken_peer_uid_ok(0, 0, 1000), "root");
    CHECK(!falken_peer_uid_ok(0, (long) (uid_t) -1, 1000), "unmapped user (-1)");
    CHECK(!falken_peer_uid_ok(0, -1, 1000), "uid -1");
    CHECK(!falken_link_peer_ok(-1), "no socket");
    {
        int sv[2];
        CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, sv) == 0 && falken_link_peer_ok(sv[0]), "a socket of this user's");
        int r = peer_from_own_pid_namespace();
        if (r < 0)
            printf("(no bubblewrap here: the sandbox's case is not tested)\n");
        else
            CHECK(r == 1, "the link seen from a PID namespace of its own (WebKit's sandbox)");
    }
    printf("%d/%d passed\n", total - failed, total);
    return failed != 0;
}
