// osyr-call-rtc: every block the C++ heap frees is zeroed first. The media keys arrive as JSON text on stdin;
// main.cpp wipes the buffers it owns, but the JSON parser makes its own copies (token buffers, strings) and frees
// them, and freed memory keeps its bytes. Replacing the global operator new/delete here wipes all such copies
// (tested: tests/call_rtc_cases.py reads the helper's memory for the key text after the keys line). OpenSSL
// cleanses its own key material. The cost is a memset per free: small blocks at 50 frames a second.
#include <malloc.h>
#include <cstdlib>
#include <cstring>
#include <new>

static void wipe_free(void *p) noexcept {
    if (!p) return;
    size_t n = malloc_usable_size(p);
    explicit_bzero(p, n);
    std::free(p);
}

static void *get(std::size_t n) {
    void *p = std::malloc(n ? n : 1);
    if (!p) throw std::bad_alloc();
    return p;
}

void *operator new(std::size_t n) { return get(n); }
void *operator new[](std::size_t n) { return get(n); }
void *operator new(std::size_t n, const std::nothrow_t &) noexcept { return std::malloc(n ? n : 1); }
void *operator new[](std::size_t n, const std::nothrow_t &) noexcept { return std::malloc(n ? n : 1); }
void operator delete(void *p) noexcept { wipe_free(p); }
void operator delete[](void *p) noexcept { wipe_free(p); }
void operator delete(void *p, std::size_t) noexcept { wipe_free(p); }
void operator delete[](void *p, std::size_t) noexcept { wipe_free(p); }
void operator delete(void *p, const std::nothrow_t &) noexcept { wipe_free(p); }
void operator delete[](void *p, const std::nothrow_t &) noexcept { wipe_free(p); }
