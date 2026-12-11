// osyr-call-rtc: the JSON-lines output and small helpers shared by the 1:1 call (main.cpp) and the group call
// (groupcall.cpp). One line per event on stdout, written whole under one lock.
#pragma once

#include "framecrypt.hpp"

#include <nlohmann/json.hpp>
#include <unistd.h>

#include <chrono>
#include <mutex>
#include <string>

namespace osyr {

using json = nlohmann::json;
using Clock = std::chrono::steady_clock;

inline std::mutex &out_mutex() { static std::mutex m; return m; }

inline void emit(const json &j) {
    std::lock_guard<std::mutex> l(out_mutex());
    std::string s = j.dump();
    s.push_back('\n');
    size_t o = 0;
    while (o < s.size()) {
        ssize_t w = ::write(1, s.data() + o, s.size() - o);
        if (w <= 0) return;
        o += (size_t)w;
    }
}

inline bool unhex(const std::string &h, size_t len, Bytes &out) {
    if (h.size() != 2 * len) return false;
    out.assign(len, 0);
    for (size_t i = 0; i < 2 * len; i++) {
        char c = h[i];
        int v = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
        if (v < 0) { wipe(out); return false; }
        out[i / 2] = (uint8_t)(out[i / 2] << 4 | v);
    }
    return true;
}

inline double now_ms() {
    return std::chrono::duration<double, std::milli>(Clock::now().time_since_epoch()).count();
}

}  // namespace osyr
