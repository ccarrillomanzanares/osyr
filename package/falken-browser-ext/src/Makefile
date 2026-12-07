# The Falken browser's web extension. Buildroot passes CC, CFLAGS, LDFLAGS and PKG_CONFIG (cross); on the build
# machine `make test` runs the tests of policy.c.
PKG_CONFIG ?= pkg-config
PKGS = wpe-web-process-extension-2.0 gio-unix-2.0
CFLAGS ?= -O2
# (override: Buildroot gives CFLAGS on the command line, which would drop these)
override CFLAGS += -fPIC -Wall -Wextra -Wno-unused-parameter -std=gnu11
LIB = libfalken-browser.so

all: $(LIB)

# The reader, as a C string (one line of the script per line of the string)
reader.h: reader.js
	{ echo '#define FALKEN_READER_JS \'; \
	  sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/^/"/' -e 's/$$/\\n" \\/' $<; echo '""'; } > $@

extension.o: extension.c reader.h policy.h
	$(CC) $(CFLAGS) $$($(PKG_CONFIG) --cflags $(PKGS)) -c -o $@ extension.c

policy.o: policy.c policy.h
	$(CC) $(CFLAGS) -c -o $@ policy.c

$(LIB): extension.o policy.o
	$(CC) -shared $(LDFLAGS) -Wl,-z,defs -Wl,--version-script=exports.map -o $@ extension.o policy.o \
		$$($(PKG_CONFIG) --libs $(PKGS))

test: test_policy.c policy.c policy.h
	cc -Wall -Wextra -O2 -o test_policy test_policy.c policy.c && ./test_policy
	cc -Wall -Wextra -g -fsanitize=address,undefined -fno-sanitize-recover=undefined -fno-omit-frame-pointer \
		-o test_policy test_policy.c policy.c && UBSAN_OPTIONS=halt_on_error=1 ./test_policy

clean:
	rm -f *.o $(LIB) reader.h test_policy

.PHONY: all test clean
