// 1:1 video frame sealing with OpenSSL (see videocrypt.hpp; videocrypto.js is the byte-exact definition).
#include "videocrypt.hpp"
#include "gcm.hpp"

#include <openssl/core_names.h>
#include <openssl/kdf.h>
#include <openssl/params.h>

namespace osyr {

static const char *RATCHET = "osyr-call ratchet v1";
static const size_t BUCKET_BASE[6] = {256, 288, 336, 368, 416, 464};

static Bytes hkdf_n(const Bytes &key, const Bytes &info, size_t n) {  // HKDF-SHA256, empty salt
    uint8_t salt[32] = {0};
    Bytes out(n);
    EVP_KDF *kdf = EVP_KDF_fetch(nullptr, "HKDF", nullptr);
    EVP_KDF_CTX *ctx = kdf ? EVP_KDF_CTX_new(kdf) : nullptr;
    EVP_KDF_free(kdf);
    if (!ctx) throw std::runtime_error("hkdf");
    char digest[] = "SHA256";
    OSSL_PARAM p[] = {
        OSSL_PARAM_construct_utf8_string(OSSL_KDF_PARAM_DIGEST, digest, 0),
        OSSL_PARAM_construct_octet_string(OSSL_KDF_PARAM_KEY, (void *)key.data(), key.size()),
        OSSL_PARAM_construct_octet_string(OSSL_KDF_PARAM_SALT, salt, sizeof salt),
        OSSL_PARAM_construct_octet_string(OSSL_KDF_PARAM_INFO, (void *)info.data(), info.size()),
        OSSL_PARAM_construct_end(),
    };
    int ok = EVP_KDF_derive(ctx, out.data(), out.size(), p);
    EVP_KDF_CTX_free(ctx);
    if (ok != 1) throw std::runtime_error("hkdf");
    return out;
}

void video_track_keys(const Bytes &k_dir, int t, Bytes &key, Bytes &salt) {
    if (k_dir.size() != 32 || (t != VIDEO_CAMERA && t != VIDEO_SCREEN)) throw std::invalid_argument("bad track");
    std::string k = "osyr-call track key v1", s = "osyr-call track salt v1";
    Bytes ik(k.begin(), k.end()), is(s.begin(), s.end());
    ik.push_back((uint8_t)t);
    is.push_back((uint8_t)t);
    key = hkdf_n(k_dir, ik, 32);
    salt = hkdf_n(k_dir, is, 12);
}

size_t video_bucket(size_t n) {
    for (size_t i = 0;; i++) {
        size_t b = BUCKET_BASE[i % 6] << (i / 6);
        if (b >= n) return b <= (4u << 20) ? b : 0;
    }
}

bool pad_video(const uint8_t *frame, size_t n, Bytes &out) {
    out.clear();
    if (n > VIDEO_MAX_FRAME) return false;
    size_t size = video_bucket(n + 4);
    if (!size) return false;
    out.assign(size, 0);
    out[0] = (uint8_t)(n >> 24); out[1] = (uint8_t)(n >> 16); out[2] = (uint8_t)(n >> 8); out[3] = (uint8_t)n;
    if (n) std::memcpy(out.data() + 4, frame, n);
    return true;
}

bool unpad_video(const Bytes &p, Bytes &out) {
    out.clear();
    if (p.size() < 4) return false;
    size_t n = (size_t)p[0] << 24 | (size_t)p[1] << 16 | (size_t)p[2] << 8 | p[3];
    if (n > VIDEO_MAX_FRAME || video_bucket(n + 4) != p.size()) return false;
    uint8_t z = 0;
    for (size_t i = n + 4; i < p.size(); i++) z |= p[i];
    if (z) return false;
    out.assign(p.begin() + 4, p.begin() + 4 + (long)n);
    return true;
}

Bytes vp8_prefix(bool key) {
    if (key) return {0x10, 0, 0, 0x9d, 0x01, 0x2a, 640 & 255, 640 >> 8, 360 & 255, 360 >> 8};
    return {0x11, 0, 0};
}

bool split_prefix(const uint8_t *buf, size_t n, bool &key, size_t &len) {
    if (n < 1) return false;
    key = !(buf[0] & 1);
    Bytes p = vp8_prefix(key);
    if (n < p.size() || std::memcmp(buf, p.data(), p.size()) != 0) return false;
    len = p.size();
    return true;
}

bool parse_video_header(const uint8_t *buf, size_t n, size_t max_kid_len, uint64_t &kid, uint64_t &ctr, size_t &len) {
    if (n < 1) return false;
    uint8_t first = buf[0];
    size_t o = 1;
    auto read = [&](size_t k, uint64_t &v) {
        if (o + k > n) return false;
        v = 0;
        for (size_t i = 0; i < k; i++) v = (v << 8) | buf[o + i];
        o += k;
        return true;
    };
    kid = (first >> 4) & 7;
    if (first & 0x80) { if (kid + 1 > max_kid_len) return false; if (!read(kid + 1, kid)) return false; }
    ctr = first & 7;
    if (first & 0x08) { if (ctr + 1 > 6) return false; if (!read(ctr + 1, ctr)) return false; }
    len = o;
    return true;
}

static void nonce(const Bytes &salt, uint64_t ctr, uint8_t iv[12]) {
    std::memcpy(iv, salt.data(), 12);
    for (int i = 0; i < 8; i++) iv[4 + i] ^= (uint8_t)(ctr >> (8 * (7 - i)));
}

// ---------- sealer ----------

VideoSealer::VideoSealer(const Bytes &k_dir, int t, uint64_t start_counter) : t_(t), ctr_(start_counter) {
    if (start_counter >= VIDEO_CTR_MAX) throw std::invalid_argument("counter");
    video_track_keys(k_dir, t, raw_, salt_);
    step_ = start_counter / VIDEO_STEP;
    for (uint64_t s = 0; s < step_; s++) { Bytes nk = hkdf32(raw_, RATCHET); wipe(raw_); raw_ = nk; }
    gcm_ = new Gcm(raw_);
}

VideoSealer::~VideoSealer() { delete gcm_; wipe(raw_); wipe(salt_); }

bool VideoSealer::seal(const uint8_t *frame, size_t n, Bytes &out) {
    out.clear();
    if (n > VIDEO_MAX_FRAME) return false;
    uint64_t ctr = ctr_;
    if (ctr >= VIDEO_CTR_MAX) return false;
    ctr_ = ctr + 1;  // taken before anything can fail: a counter is never used twice
    uint64_t step = ctr / VIDEO_STEP;
    if (step != step_) {
        while (step_ < step) { Bytes nk = hkdf32(raw_, RATCHET); wipe(raw_); raw_ = nk; step_++; }
        delete gcm_;
        gcm_ = nullptr;
        gcm_ = new Gcm(raw_);
    }
    Bytes aad = vp8_prefix(vp8_is_key(frame, n));
    Bytes h = frame_header((uint64_t)t_ << 32 | step, ctr);
    aad.insert(aad.end(), h.begin(), h.end());
    uint8_t iv[12];
    nonce(salt_, ctr, iv);
    Bytes padded;
    if (!pad_video(frame, n, padded)) return false;
    out = aad;
    out.reserve(aad.size() + padded.size() + 16);
    bool ok = gcm_->seal(iv, aad, padded.data(), padded.size(), out);
    wipe(padded);
    if (!ok) { out.clear(); return false; }
    return true;
}

// ---------- opener ----------

VideoOpener::VideoOpener(const Bytes &k_dir) {
    for (int t = 1; t <= 2; t++) {
        Bytes key;
        video_track_keys(k_dir, t, key, streams_[t].salt);
        streams_[t].keys[0] = Step{key, new Gcm(key)};
    }
}

VideoOpener::~VideoOpener() {
    for (auto &st : streams_) {
        for (auto &kv : st.keys) { delete kv.second.gcm; wipe(kv.second.raw); }
        wipe(st.salt);
    }
}

bool VideoOpener::open(const uint8_t *buf, size_t n, Bytes &out, int &t) {
    out.clear();
    t = 0;
    bool key;
    size_t plen, hl;
    uint64_t kid, ctr;
    if (!buf || !split_prefix(buf, n, key, plen) || !parse_video_header(buf + plen, n - plen, 5, kid, ctr, hl) ||
        n < plen + hl + 16) { dropped[0].bad++; return false; }
    uint64_t tt = kid >> 32, step = kid & 0xffffffffULL;
    if ((tt != 1 && tt != 2) || ctr >= VIDEO_CTR_MAX || step != ctr / VIDEO_STEP) { dropped[0].bad++; return false; }
    t = (int)tt;
    Stream &st = streams_[t];
    VideoDrops &d = dropped[t];
    if (st.highest >= (int64_t)REPLAY_WINDOW && ctr <= (uint64_t)st.highest - REPLAY_WINDOW) { d.old++; return false; }
    if (st.seen.count(ctr)) { d.replay++; return false; }
    Gcm *gcm = nullptr;
    Step pending{{}, nullptr};
    auto k = st.keys.find(step);
    if (k != st.keys.end()) gcm = k->second.gcm;
    else if (step == st.top + 1) {
        pending.raw = hkdf32(st.keys[st.top].raw, RATCHET);
        pending.gcm = new Gcm(pending.raw);
        gcm = pending.gcm;
    } else { d.nokey++; return false; }
    uint8_t iv[12];
    nonce(st.salt, ctr, iv);
    Bytes padded;
    bool ok = gcm->open(iv, buf, plen + hl, buf + plen + hl, n - plen - hl, padded) && unpad_video(padded, out) &&
              vp8_is_key(out.data(), out.size()) == key;
    wipe(padded);
    if (!ok) {
        wipe(out);
        if (pending.gcm) { delete pending.gcm; wipe(pending.raw); }
        d.bad++;
        return false;
    }
    if (pending.gcm) {  // only an authentic frame moves the ratchet; keep the step before it
        st.keys[step] = std::move(pending);
        st.top = step;
        for (auto x = st.keys.begin(); x != st.keys.end();) {
            if (x->first + 1 < step) { delete x->second.gcm; wipe(x->second.raw); x = st.keys.erase(x); }
            else ++x;
        }
    }
    st.seen.insert(ctr);
    if ((int64_t)ctr > st.highest) {
        st.highest = (int64_t)ctr;
        if (ctr >= REPLAY_WINDOW) st.seen.erase(st.seen.begin(), st.seen.upper_bound(ctr - REPLAY_WINDOW));
    }
    return true;
}

}  // namespace osyr
