/* Tests of policy.c on the build machine: cc -o test_policy test_policy.c policy.c && ./test_policy */
#include "policy.h"

#include <stdio.h>

static int failed, total;

#define CHECK(cond, what) do { total++; if (!(cond)) { failed++; printf("FAIL %s\n", what); } } while (0)

int main(void)
{
    /* Refused: what only the person types */
    CHECK(falken_sensitive("password", NULL, "x", NULL, NULL, NULL), "type password");
    CHECK(falken_sensitive("PASSWORD", NULL, NULL, NULL, NULL, NULL), "type in capitals");
    CHECK(falken_sensitive("text", "one-time-code", NULL, NULL, NULL, NULL), "autocomplete one-time-code");
    CHECK(falken_sensitive("text", "section-a billing cc-number", NULL, NULL, NULL, NULL), "autocomplete cc-number");
    CHECK(falken_sensitive("text", "cc-csc", NULL, NULL, NULL, NULL), "autocomplete cc-csc");
    CHECK(falken_sensitive("text", "current-password", NULL, NULL, NULL, NULL), "autocomplete current-password");
    CHECK(falken_sensitive("text", NULL, "otp", NULL, NULL, NULL), "name otp");
    CHECK(falken_sensitive("text", NULL, "otpCode", NULL, NULL, NULL), "name otpCode");
    CHECK(falken_sensitive("tel", NULL, "user[otp_code]", NULL, NULL, NULL), "name user[otp_code]");
    CHECK(falken_sensitive("text", NULL, NULL, "card-cvc", NULL, NULL), "id card-cvc");
    CHECK(falken_sensitive("text", NULL, "cvv2", NULL, NULL, NULL), "name cvv2");
    CHECK(falken_sensitive("text", NULL, "cardNumber", NULL, NULL, NULL), "name cardNumber");
    CHECK(falken_sensitive("text", NULL, NULL, NULL, "Card number", NULL), "placeholder Card number");
    CHECK(falken_sensitive("text", NULL, NULL, NULL, NULL, "Número de tarjeta"), "label Número de tarjeta");
    CHECK(falken_sensitive("text", NULL, NULL, NULL, NULL, "Contraseña"), "label Contraseña");
    CHECK(falken_sensitive("text", NULL, NULL, NULL, NULL, "Código de verificación"), "label Código de verificación");
    CHECK(falken_sensitive("text", NULL, NULL, NULL, "Mot de passe", NULL), "Mot de passe");
    CHECK(falken_sensitive("text", NULL, "Kennwort", NULL, NULL, NULL), "Kennwort");
    CHECK(falken_sensitive("text", NULL, "pin", NULL, NULL, NULL), "name pin");
    CHECK(falken_sensitive("text", NULL, "iban", NULL, NULL, NULL), "name iban");
    CHECK(falken_sensitive("text", NULL, NULL, NULL, NULL, "One-time code"), "label One-time code");
    CHECK(falken_sensitive("text", NULL, NULL, NULL, NULL, "Security code (3 digits)"), "label security code");
    /* Written by the assistant: ordinary fields */
    CHECK(!falken_sensitive("text", NULL, "q", "search", "Search", NULL), "search box");
    CHECK(!falken_sensitive("email", "email", "email", NULL, "you@example.org", "Email"), "email");
    CHECK(!falken_sensitive("text", "postal-code", "zip", NULL, "Postal code", NULL), "postal code");
    CHECK(!falken_sensitive("text", NULL, "promo", NULL, "Promo code", NULL), "promo code");
    CHECK(!falken_sensitive("text", NULL, "footprint", NULL, NULL, NULL), "footprint is not otp");
    CHECK(!falken_sensitive("text", NULL, "spinner", NULL, "Shipping", NULL), "spinner is not pin");
    CHECK(!falken_sensitive("text", "name", "fullname", NULL, NULL, "Name"), "name");
    CHECK(!falken_sensitive(NULL, NULL, NULL, NULL, NULL, NULL), "nothing said");
    CHECK(!falken_sensitive("text", NULL, "kw", NULL, "Palabra clave", NULL), "a keyword search");
    CHECK(falken_sensitive("text", NULL, NULL, NULL, NULL, "Clave de acceso"), "clave de acceso");
    /* Payment fields */
    CHECK(falken_card("text", "cc-name", NULL, NULL, NULL, NULL), "card cc-name");
    CHECK(falken_card("text", NULL, NULL, NULL, NULL, "Name on card"), "card name on card");
    CHECK(falken_card("text", NULL, "IBAN", NULL, NULL, NULL), "card iban");
    CHECK(!falken_card("text", "email", "email", NULL, NULL, "Email"), "not a card");
    CHECK(!falken_card("password", NULL, "password", NULL, NULL, NULL), "a password is not a card");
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
    printf("%d/%d passed\n", total - failed, total);
    return failed != 0;
}
