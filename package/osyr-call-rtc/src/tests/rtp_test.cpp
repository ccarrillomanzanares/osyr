// Unit test of rtp.hpp: well-formed packets give the right payload; hostile ones give nothing and never read
// past the end (run under -fsanitize=address by tests/call_rtc_cases.py when available).
#include "rtp.hpp"

#include <cstdio>
#include <vector>

using osyr::RtpInfo;
static int fails = 0, passes = 0;
static void ok(bool c, const char *m) { if (c) passes++; else { fails++; std::printf("FAIL %s\n", m); } }

static std::vector<uint8_t> pkt(uint8_t b0, uint8_t pt, std::vector<uint8_t> rest) {
    std::vector<uint8_t> p = {b0, pt, 0x12, 0x34, 0, 0, 0x03, 0xc0, 1, 2, 3, 4};
    p.insert(p.end(), rest.begin(), rest.end());
    return p;
}
static bool parse(const std::vector<uint8_t> &p, RtpInfo &r, int pt = 111) {
    // a copy exactly the packet's size, so a read past the end is caught by the address sanitizer
    std::vector<uint8_t> c(p);
    c.shrink_to_fit();
    return osyr::rtp_payload(c.data(), c.size(), pt, r);
}

int main() {
    RtpInfo r;
    ok(parse(pkt(0x80, 111, {9, 9, 9}), r) && r.off == 12 && r.end == 15 && r.seq == 0x1234 && r.ts == 960, "plain packet");
    ok(!parse(pkt(0x80, 112, {9}), r), "other payload type");
    ok(!parse(pkt(0x80, 111, {}), r), "no payload");
    ok(!parse(pkt(0x40, 111, {9}), r), "version 1");
    ok(!parse(pkt(0x80, 200, {9}), r) && !parse(pkt(0x80, 201, {9}), r), "RTCP");
    ok(!parse({0x80, 111, 0}, r), "shorter than a header");
    ok(!osyr::rtp_payload(nullptr, 0, 111, r), "null");
    // CSRC
    ok(parse(pkt(0x81, 111, {0, 0, 0, 1, 7}), r) && r.off == 16 && r.end == 17, "one CSRC");
    ok(!parse(pkt(0x8f, 111, {1, 2, 3}), r), "15 CSRCs in a short packet");
    ok(!parse(pkt(0x81, 111, {0, 0, 0, 1}), r), "CSRC leaves no payload");
    // extensions
    ok(parse(pkt(0x90, 111, {0xbe, 0xde, 0, 1, 1, 2, 3, 4, 5}), r) && r.off == 20 && r.end == 21, "one-word extension");
    ok(!parse(pkt(0x90, 111, {0xbe, 0xde, 0xff, 0xff, 1, 2}), r), "extension length past the end");
    ok(!parse(pkt(0x90, 111, {0xbe, 0xde}), r), "extension header cut");
    ok(!parse(pkt(0x9f, 111, {0xbe, 0xde, 0, 0}), r), "extension after CSRCs past the end");
    ok(!parse(pkt(0x90, 111, {0xbe, 0xde, 0, 1, 1, 2, 3, 4}), r), "extension leaves no payload");
    // padding
    ok(parse(pkt(0xa0, 111, {7, 7, 0, 2}), r) && r.end == 14, "padding of 2");
    ok(!parse(pkt(0xa0, 111, {7, 0}), r), "padding of 0 (invalid)");
    ok(!parse(pkt(0xa0, 111, {7, 200}), r), "padding longer than the packet");
    ok(!parse(pkt(0xa0, 111, {7, 2}), r), "padding eats the payload");
    ok(!parse(pkt(0xb1, 111, {0, 0, 0, 1, 0xbe, 0xde, 0, 0, 9, 6}), r), "padding reaching into the header");
    // every length of a random-ish packet: never crashes, payload always inside
    std::vector<uint8_t> big = pkt(0xbf, 111, std::vector<uint8_t>(300, 0x41));
    bool inside = true;
    for (size_t n = 0; n <= big.size(); n++) {
        for (int b0 : {0x80, 0x90, 0xa0, 0xb0, 0xbf, 0x8f, 0xaf}) {
            std::vector<uint8_t> p(big.begin(), big.begin() + n);
            if (!p.empty()) p[0] = (uint8_t)b0;
            if (osyr::rtp_payload(p.data(), p.size(), 0x41 & 0x7f, r) || parse(p, r)) inside &= r.off < r.end && r.end <= n;
        }
    }
    ok(inside, "every prefix of a hostile packet: payload inside or nothing");
    // extension ids (RFC 8285)
    auto ids = [](const std::vector<uint8_t> &p) { std::vector<uint8_t> c(p); c.shrink_to_fit(); std::vector<unsigned> v;
                                                   osyr::rtp_ext_ids(c.data(), c.size(), [&](unsigned id) { v.push_back(id); }); return v; };
    ok(ids(pkt(0x90, 111, {0xbe, 0xde, 0, 2, 0x10, 0x55, 0, 0x30, 0x66, 0, 0, 0, 9})) == std::vector<unsigned>({1, 3}), "one-byte ids 1 and 3 (padding skipped)");
    ok(ids(pkt(0x90, 111, {0x10, 0x00, 0, 1, 5, 1, 0xaa, 0, 9})) == std::vector<unsigned>({5}), "two-byte id 5");
    ok(ids(pkt(0x80, 111, {9})).empty(), "no extension, no ids");
    ok(ids(pkt(0x90, 111, {0xbe, 0xde, 0, 1, 0x1f, 0, 0, 0, 9})).empty(), "an element longer than the extension: nothing");
    ok(ids(pkt(0x90, 111, {0xbe, 0xde, 0, 1, 0xf0, 0, 0, 0, 9})).empty(), "id 15 stops");
    bool safe = true;
    for (size_t n = 0; n <= big.size(); n++) {
        std::vector<uint8_t> p(big.begin(), big.begin() + n);
        if (!p.empty()) p[0] = 0x90;
        if (p.size() > 13) { p[12] = 0xbe; p[13] = 0xde; }
        for (unsigned id : ids(p)) safe &= id >= 1 && id <= 14;
    }
    ok(safe, "every prefix of a hostile packet: ids in range, no read past the end");
    std::printf("rtp: %d passed, %d failed\n", passes, fails);
    return fails ? 1 : 0;
}
