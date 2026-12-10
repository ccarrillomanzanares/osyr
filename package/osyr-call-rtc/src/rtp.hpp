// OSYR private calls: where the payload of an incoming RTP packet is (RFC 3550 5.1, RFC 8285 extensions,
// RFC 5761 RTCP on the same port), with every length checked against the packet. Header-only; unit-tested by
// tests/rtp_test.cpp with hostile packets (lengths past the end, padding longer than the packet, CSRC lists and
// extensions that leave no payload).
#pragma once

#include <cstddef>
#include <cstdint>

namespace osyr {

struct RtpInfo {
    uint16_t seq = 0;
    uint32_t ts = 0;
    size_t off = 0, end = 0;  // payload = [off, end), off < end <= n
};

// false: not RTP version 2, RTCP, another payload type, or malformed (nothing to read).
inline bool rtp_payload(const uint8_t *b, size_t n, int want_pt, RtpInfo &r) {
    if (!b || n < 12 || (b[0] >> 6) != 2) return false;
    if (b[1] >= 192 && b[1] <= 223) return false;  // RTCP (RFC 5761)
    if ((b[1] & 0x7f) != want_pt) return false;
    size_t h = 12 + 4 * (size_t)(b[0] & 0x0f);  // CSRC list
    if (h > n) return false;
    if (b[0] & 0x10) {  // header extension: 4 bytes + 4 * length
        if (n - h < 4) return false;
        size_t ext = 4 * (size_t)((b[h + 2] << 8) | b[h + 3]);
        if (n - h - 4 < ext) return false;
        h += 4 + ext;
    }
    size_t end = n;
    if (b[0] & 0x20) {  // padding: the last byte counts the padding, itself included
        size_t pad = b[n - 1];
        if (pad == 0 || pad > n - h) return false;
        end = n - pad;
    }
    if (h >= end) return false;
    r.seq = (uint16_t)(b[2] << 8 | b[3]);
    r.ts = (uint32_t)b[4] << 24 | (uint32_t)b[5] << 16 | (uint32_t)b[6] << 8 | b[7];
    r.off = h;
    r.end = end;
    return true;
}

// The ids of the RFC 8285 header extension elements of an RTP packet (one-byte profile 0xBEDE: ids 1-14; two-byte
// profile 0x100X: ids 1-255), each passed to f(id); nothing for a packet without an extension or a malformed one.
// The helper reports them (stats "ext_ids") so that a test can map them to the negotiated URIs and check that no
// audio-level extension (who talks when, in the clear) ever arrives.
template <class F>
inline void rtp_ext_ids(const uint8_t *b, size_t n, F f) {
    if (!b || n < 12 || (b[0] >> 6) != 2 || !(b[0] & 0x10)) return;
    size_t h = 12 + 4 * (size_t)(b[0] & 0x0f);
    if (h > n || n - h < 4) return;
    unsigned profile = (unsigned)(b[h] << 8 | b[h + 1]);
    size_t len = 4 * (size_t)((b[h + 2] << 8) | b[h + 3]);
    if (n - h - 4 < len) return;
    const uint8_t *e = b + h + 4, *end = e + len;
    if (profile == 0xBEDE) {
        while (e < end) {
            if (*e == 0) { e++; continue; }       // padding
            unsigned id = *e >> 4, l = (*e & 0x0f) + 1;
            if (id == 15) return;                  // reserved: stop
            if ((size_t)(end - e) < 1 + l) return;
            f(id);
            e += 1 + l;
        }
    } else if ((profile & 0xfff0) == 0x1000) {
        while (e < end) {
            if (*e == 0) { e++; continue; }
            if (end - e < 2) return;
            unsigned id = e[0], l = e[1];
            if ((size_t)(end - e) < 2 + (size_t)l) return;
            f(id);
            e += 2 + l;
        }
    }
}

}  // namespace osyr
