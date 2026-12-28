/* The module called from many threads, with Initialize and Finalize twice over and attribute buffers too short
 * (tests/certbridge_cases.py, built with sanitizers). Usage: threads SEED_TOKENS. No vault: XDG_RUNTIME_DIR names
 * none. */
#include "../../../package/osyr-vault-pkcs11/src/osyr-vault-pkcs11.c"
#include <stdio.h>

static CK_FUNCTION_LIST *f;

static void hold(void)    /* the list as read from the seed, believed for good */
{
    size_t i;
    pthread_mutex_lock(&lock);
    for (i = 0; i < current->count; i++)
        current->obj[i].handle = handle_of(current, &current->obj[i]);
    pthread_mutex_unlock(&lock);
    refreshed = 1;
    refreshed_at = INT64_MAX / 2;
}

static void *reader(void *arg)
{
    static const CK_ATTRIBUTE_TYPE types[] = { CKA_VALUE, CKA_LABEL, CKA_SUBJECT, CKA_ID, CKA_MODULUS, CKA_CLASS };
    int round;
    for (round = 0; round < 200; round++) {
        CK_SESSION_HANDLE s;
        CK_OBJECT_HANDLE found[OBJECTS_MAX];
        CK_ULONG n = 0, i, t;
        if (f->C_OpenSession(SLOT_ID, CKF_SERIAL_SESSION, NULL, NULL, &s) != CKR_OK)
            continue;
        if (f->C_FindObjectsInit(s, NULL, 0) == CKR_OK) {
            f->C_FindObjects(s, found, OBJECTS_MAX, &n);
            f->C_FindObjectsFinal(s);
        }
        for (i = 0; i < n; i++)
            for (t = 0; t < sizeof(types) / sizeof(types[0]); t++) {
                unsigned char *buf = malloc(5);      /* (a write past 5 bytes is caught) */
                CK_ATTRIBUTE a = { types[t], buf, 5 };
                CK_RV rv = f->C_GetAttributeValue(s, found[i], &a, 1);
                if (rv == CKR_OK && a.ulValueLen > 5)
                    abort();
                a.ulValueLen = 0;
                f->C_GetAttributeValue(s, found[i], &a, 1);
                free(buf);
            }
        f->C_CloseSession(s);
    }
    return arg;
}

static void *toggler(void *arg)
{
    int i;
    for (i = 0; i < 300; i++) {
        f->C_Initialize(NULL);
        f->C_Initialize(NULL);
        f->C_Finalize(NULL);
        f->C_Finalize(NULL);
    }
    return arg;
}

int main(int argc, char **argv)
{
    static char seed[ANSWER_MAX];
    pthread_t t[8];
    FILE *in = argc == 2 ? fopen(argv[1], "rb") : NULL;
    size_t len = in ? fread(seed, 1, sizeof(seed), in) : 0;
    int i;
    if (in)
        fclose(in);
    unsetenv("XDG_RUNTIME_DIR");
    C_GetFunctionList(&f);
    if (f->C_Initialize(NULL) != CKR_OK || f->C_Initialize(NULL) != CKR_CRYPTOKI_ALREADY_INITIALIZED)
        return 3;
    if (!parse_tokens(seed, len, current) || current->certs < 1)
        return 4;
    hold();
    for (i = 0; i < 6; i++)
        pthread_create(&t[i], NULL, reader, NULL);
    for (i = 0; i < 6; i++)
        pthread_join(t[i], NULL);
    for (i = 0; i < 8; i++)
        pthread_create(&t[i], NULL, i < 6 ? reader : toggler, NULL);
    for (i = 0; i < 8; i++)
        pthread_join(t[i], NULL);
    f->C_Finalize(NULL);
    if (f->C_Finalize(NULL) != CKR_CRYPTOKI_NOT_INITIALIZED || f->C_GetSlotList(0, NULL, &(CK_ULONG){0}) !=
        CKR_CRYPTOKI_NOT_INITIALIZED)
        return 5;
    puts("done");
    return 0;
}
