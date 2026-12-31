/* A stand-in for the browser's main process (tests/certbridge_cases.py). For each line on its standard input, one
 * connection to the vault's socket, and the answer's line printed. A certificate request goes as the module sends it
 * (certificate-hello, then the request with its nonce); any other line is sent as it is. "exec": the same program
 * with the same arguments takes this one's place. Its own arguments are not read. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

static char line[65536], out[1 << 20];

static int answer(int fd)
{
    size_t n = 0;
    ssize_t k;
    while (n + 1 < sizeof(out) && (k = read(fd, out + n, 1)) > 0) {
        if (out[n++] == '\n')
            break;
    }
    out[n] = 0;
    return n != 0;
}

int main(int argc, char **argv)
{
    const char *run = getenv("XDG_RUNTIME_DIR");
    (void)argc;
    while (fgets(line, sizeof(line), stdin)) {
        static const char cert[] = "{\"op\": \"certificate-";
        static const char hello[] = "{\"op\": \"certificate-hello\"}\n";
        struct sockaddr_un a;
        int fd, sent = 1;
        if (strcmp(line, "exec\n") == 0) {
            puts("{\"ok\": true}");
            fflush(stdout);
            execv(argv[0], argv);
            return 1;
        }
        fd = socket(AF_UNIX, SOCK_STREAM, 0);
        memset(&a, 0, sizeof(a));
        a.sun_family = AF_UNIX;
        snprintf(a.sun_path, sizeof(a.sun_path), "%s/osyr/passwords/vault.sock", run ? run : "");
        if (fd < 0 || connect(fd, (struct sockaddr *)&a, sizeof(a)) != 0) {
            puts("{\"ok\": false, \"code\": \"NO_VAULT\"}");
            goto next;
        }
        if (strncmp(line, cert, sizeof(cert) - 1) == 0) {
            char *nonce, *end, start[128];
            if (write(fd, hello, sizeof(hello) - 1) < 0 || !answer(fd))
                sent = 0;
            else if ((nonce = strstr(out, "\"nonce\": \"")) == NULL || (end = strchr(nonce + 10, '"')) == NULL) {
                fputs(out, stdout);      /* (the hello was refused: that is the answer) */
                goto next;
            } else {
                snprintf(start, sizeof(start), "{\"nonce\": \"%.*s\", ", (int)(end - nonce - 10), nonce + 10);
                sent = write(fd, start, strlen(start)) >= 0 && write(fd, line + 1, strlen(line + 1)) >= 0;
            }
        } else {
            sent = write(fd, line, strlen(line)) >= 0;
        }
        if (sent && answer(fd))
            fputs(out, stdout);
        else
            puts("{\"ok\": false, \"code\": \"NO_ANSWER\"}");
    next:
        fflush(stdout);
        if (fd >= 0)
            close(fd);
    }
    return 0;
}
