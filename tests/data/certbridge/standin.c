/* A stand-in for the browser's main process (tests/certbridge_cases.py): for each line on its standard input, one
 * connection to the vault's socket, that line sent, the answer's line printed. Its arguments are not read. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

int main(void)
{
    static char line[65536], out[1 << 20];
    const char *run = getenv("XDG_RUNTIME_DIR");
    while (fgets(line, sizeof(line), stdin)) {
        struct sockaddr_un a;
        ssize_t k;
        size_t n = 0;
        int fd = socket(AF_UNIX, SOCK_STREAM, 0);
        memset(&a, 0, sizeof(a));
        a.sun_family = AF_UNIX;
        snprintf(a.sun_path, sizeof(a.sun_path), "%s/osyr/passwords/vault.sock", run ? run : "");
        if (fd < 0 || connect(fd, (struct sockaddr *)&a, sizeof(a)) != 0 || write(fd, line, strlen(line)) < 0) {
            puts("{\"ok\": false, \"code\": \"NO_VAULT\"}");
        } else {
            while (n + 1 < sizeof(out) && (k = read(fd, out + n, sizeof(out) - 1 - n)) > 0)
                n += (size_t)k;
            out[n] = 0;
            if (n)
                fputs(out, stdout);
            else
                puts("{\"ok\": false, \"code\": \"NO_ANSWER\"}");
        }
        fflush(stdout);
        close(fd);
    }
    return 0;
}
