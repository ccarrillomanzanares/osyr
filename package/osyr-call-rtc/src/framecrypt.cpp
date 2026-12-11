// Voice frame sealing with OpenSSL (see framecrypt.hpp; callcrypto.js is the byte-exact definition).
#include "framecrypt.hpp"

#include <openssl/core_names.h>
#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/kdf.h>
#include <openssl/params.h>

#include <cstring>
#include <stdexcept>

namespace osyr {

class Gcm {
public:
    explicit Gcm(const Bytes &key) {
        enc_ = EVP_CIPHER_CTX_new();
        dec_ = EVP_CIPHER_CTX_new();
        if (!enc_ || !dec_ || key.size() != 32 ||
            EVP_EncryptInit_ex(enc_, EVP_aes_256_gcm(), nullptr, key.data(), nullptr) != 1 ||
            EVP_DecryptInit_ex(dec_, EVP_aes_256_gcm(), nullptr, key.data(), nullptr) != 1) {
            EVP_CIPHER_CTX_free(enc_);
            EVP_CIPHER_CTX_free(dec_);
            throw std::runtime_error("aes-gcm init");
        }
    }
    ~Gcm() { EVP_CIPHER_CTX_free(enc_); EVP_CIPHER_CTX_free(dec_); }

    bool seal(const uint8_t *iv, const Bytes &aad, const uint8_t *pt, size_t n, Bytes &out) {
        size_t o = out.size();
        out.resize(o + n + 16);
        int len = 0, fin = 0;
        if (EVP_EncryptInit_ex(enc_, nullptr, nullptr, nullptr, iv) != 1) return false;
        if (EVP_EncryptUpdate(enc_, nullptr, &len, aad.data(), (int)aad.size()) != 1) return false;
        if (n && EVP_EncryptUpdate(enc_, out.data() + o, &len, pt, (int)n) != 1) return false;
        if (!n) len = 0;
        if (EVP_EncryptFinal_ex(enc_, out.data() + o + len, &fin) != 1) return false;
        return EVP_CIPHER_CTX_ctrl(enc_, EVP_CTRL_GCM_GET_TAG, 16, out.data() + o + n) == 1;
    }

    bool open(const uint8_t *iv, const uint8_t *aad, size_t aadn, const uint8_t *ct, size_t n, Bytes &out) {
        if (n < 16) return false;
        size_t m = n - 16;
        out.resize(m);
        int len = 0, fin = 0;
        uint8_t tag[16];
        std::memcpy(tag, ct + m, 16);
        if (EVP_DecryptInit_ex(dec_, nullptr, nullptr, nullptr, iv) != 1) return false;
        if (EVP_DecryptUpdate(dec_, nullptr, &len, aad, (int)aadn) != 1) return false;
        if (m && EVP_DecryptUpdate(dec_, out.data(), &len, ct, (int)m) != 1) return false;
        if (EVP_CIPHER_CTX_ctrl(dec_, EVP_CTRL_GCM_SET_TAG, 16, tag) != 1) return false;
        uint8_t spare[16];
        if (EVP_DecryptFinal_ex(dec_, m ? out.data() + len : spare, &fin) != 1) {
            OPENSSL_cleanse(out.data(), out.size());
            out.clear();
            return false;
        }
        return true;
    }

private:
    EVP_CIPHER_CTX *enc_ = nullptr, *dec_ = nullptr;
};

void wipe(Bytes &b) {
    if (!b.empty()) OPENSSL_cleanse(b.data(), b.size());
    b.clear();
}

static void minimal(uint64_t v, Bytes &out) {  // big-endian, at least one byte
    uint8_t tmp[8];
    int n = 0;
    do { tmp[n++] = (uint8_t)(v & 255); v >>= 8; } while (v > 0);
    while (n) out.push_back(tmp[--n]);
}

Bytes frame_header(uint64_t kid, uint64_t ctr) {
    Bytes out(1, 0), tail;
    if (kid < 8) out[0] |= (uint8_t)(kid << 4);
    else { size_t s = tail.size(); minimal(kid, tail); out[0] |= 0x80 | (uint8_t)((tail.size() - s - 1) << 4); }
    if (ctr < 8) out[0] |= (uint8_t)ctr;
    else { size_t s = tail.size(); minimal(ctr, tail); out[0] |= 0x08 | (uint8_t)(tail.size() - s - 1); }
    out.insert(out.end(), tail.begin(), tail.end());
    return out;
}

bool parse_frame_header(const uint8_t *buf, size_t n, uint64_t &kid, uint64_t &ctr, size_t &len) {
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
    if (first & 0x80) { if (kid + 1 > 6) return false; if (!read(kid + 1, kid)) return false; }
    ctr = first & 7;
    if (first & 0x08) { if (ctr + 1 > 6) return false; if (!read(ctr + 1, ctr)) return false; }
    if (ctr >= FRAME_CTR_MAX) return false;
    len = o;
    return true;
}

Bytes hkdf32(const Bytes &key, const char *info) {
    uint8_t salt[32] = {0};
    Bytes out(32);
    EVP_KDF *kdf = EVP_KDF_fetch(nullptr, "HKDF", nullptr);
    EVP_KDF_CTX *ctx = kdf ? EVP_KDF_CTX_new(kdf) : nullptr;
    EVP_KDF_free(kdf);
    if (!ctx) throw std::runtime_error("hkdf");
    char digest[] = "SHA256";
    OSSL_PARAM p[] = {
        OSSL_PARAM_construct_utf8_string(OSSL_KDF_PARAM_DIGEST, digest, 0),
        OSSL_PARAM_construct_octet_string(OSSL_KDF_PARAM_KEY, (void *)key.data(), key.size()),
        OSSL_PARAM_construct_octet_string(OSSL_KDF_PARAM_SALT, salt, sizeof salt),
        OSSL_PARAM_construct_octet_string(OSSL_KDF_PARAM_INFO, (void *)info, std::strlen(info)),
        OSSL_PARAM_construct_end(),
    };
    int ok = EVP_KDF_derive(ctx, out.data(), out.size(), p);
    EVP_KDF_CTX_free(ctx);
    if (ok != 1) throw std::runtime_error("hkdf");
    return out;
}

Bytes ratchet_key(const Bytes &key) { return hkdf32(key, "osyr-call ratchet v1"); }

bool pad_frame(const uint8_t *frame, size_t n, Bytes &out) { return pad_unit(frame, n, FRAME_PAD, out); }
bool unpad_frame(const Bytes &p, Bytes &out) { return unpad_unit(p, FRAME_PAD, out); }

bool pad_unit(const uint8_t *frame, size_t n, size_t unit, Bytes &out) {
    if (n > 65535) return false;
    size_t size = (n + 2 + unit - 1) / unit * unit;
    out.assign(size, 0);
    out[0] = (uint8_t)(n >> 8);
    out[1] = (uint8_t)n;
    if (n) std::memcpy(out.data() + 2, frame, n);
    return true;
}

bool unpad_unit(const Bytes &p, size_t unit, Bytes &out) {
    out.clear();
    if (p.size() < unit || p.size() % unit) return false;
    size_t n = (size_t)p[0] << 8 | p[1];
    if (n + 2 > p.size() || (n + 2 + unit - 1) / unit * unit != p.size()) return false;
    uint8_t z = 0;
    for (size_t i = n + 2; i < p.size(); i++) z |= p[i];
    if (z) return false;
    out.assign(p.begin() + 2, p.begin() + 2 + (long)n);
    return true;
}

static void frame_nonce(const Bytes &salt, uint64_t ctr, uint8_t iv[12]) {
    std::memcpy(iv, salt.data(), 12);
    for (int i = 0; i < 8; i++) iv[4 + i] ^= (uint8_t)(ctr >> (8 * (7 - i)));
}

// ---------- sealer ----------

FrameSealer::FrameSealer(const Bytes &key, const Bytes &salt, uint64_t start_counter, bool key_is_epoch_key)
    : salt_(salt), raw_(key), ctr_(start_counter), epoch_(start_counter / FRAME_RATCHET), gcm_(nullptr) {
    if (key.size() != 32 || salt.size() != 12) throw std::invalid_argument("bad frame key");
    if (!key_is_epoch_key)
        for (uint64_t e = 0; e < epoch_; e++) { Bytes n = ratchet_key(raw_); wipe(raw_); raw_ = n; }
    gcm_ = new Gcm(raw_);
}

FrameSealer::~FrameSealer() { delete gcm_; wipe(raw_); }

bool FrameSealer::seal(const uint8_t *frame, size_t n, Bytes &out) {
    out.clear();
    uint64_t ctr = ctr_;
    if (ctr >= FRAME_CTR_MAX) return false;
    ctr_ = ctr + 1;  // taken before anything can fail: a counter is never used twice
    uint64_t e = ctr / FRAME_RATCHET;
    if (e != epoch_) {
        while (epoch_ < e) { Bytes nk = ratchet_key(raw_); wipe(raw_); raw_ = nk; epoch_++; }
        delete gcm_;
        gcm_ = nullptr;  // (a throwing constructor must not leave a pointer the destructor frees again)
        gcm_ = new Gcm(raw_);
    }
    Bytes header = frame_header(e, ctr);
    uint8_t iv[12];
    frame_nonce(salt_, ctr, iv);
    Bytes padded;
    if (!pad_frame(frame, n, padded)) return false;
    out = header;
    bool ok = gcm_->seal(iv, header, padded.data(), padded.size(), out);
    wipe(padded);
    if (!ok) { out.clear(); return false; }
    return true;
}

// ---------- opener ----------

FrameOpener::FrameOpener(const Bytes &key, const Bytes &salt) : salt_(salt) {
    if (key.size() != 32 || salt.size() != 12) throw std::invalid_argument("bad frame key");
    keys_[0] = Epoch{key, new Gcm(key)};
}

FrameOpener::~FrameOpener() {
    for (auto &kv : keys_) { delete kv.second.gcm; wipe(kv.second.raw); }
}

bool FrameOpener::open(const uint8_t *buf, size_t n, Bytes &out) {
    out.clear();
    uint64_t kid, ctr;
    size_t hl;
    if (!parse_frame_header(buf, n, kid, ctr, hl) || n < hl + 16) { dropped.bad++; return false; }
    if (kid != ctr / FRAME_RATCHET) { dropped.bad++; return false; }
    if (highest_ >= (int64_t)REPLAY_WINDOW && ctr <= (uint64_t)highest_ - REPLAY_WINDOW) { dropped.old++; return false; }
    if (seen_.count(ctr)) { dropped.replay++; return false; }

    Gcm *gcm = nullptr;
    Epoch pending{{}, nullptr};
    auto it = keys_.find(kid);
    if (it != keys_.end()) gcm = it->second.gcm;
    else if (kid == top_ + 1) {
        pending.raw = ratchet_key(keys_[top_].raw);
        pending.gcm = new Gcm(pending.raw);
        gcm = pending.gcm;
    } else { dropped.epoch++; return false; }

    uint8_t iv[12];
    frame_nonce(salt_, ctr, iv);
    Bytes padded;
    bool ok = gcm->open(iv, buf, hl, buf + hl, n - hl, padded) && unpad_frame(padded, out);
    wipe(padded);
    if (!ok) {
        out.clear();
        if (pending.gcm) { delete pending.gcm; wipe(pending.raw); }
        dropped.bad++;
        return false;
    }
    if (pending.gcm) {  // only an authentic frame moves the ratchet; keep two epochs
        keys_[kid] = std::move(pending);
        top_ = kid;
        for (auto k = keys_.begin(); k != keys_.end();) {
            if (k->first + 1 < kid) { delete k->second.gcm; wipe(k->second.raw); k = keys_.erase(k); }
            else ++k;
        }
    }
    seen_.insert(ctr);
    if ((int64_t)ctr > highest_) {
        highest_ = (int64_t)ctr;
        if (ctr >= REPLAY_WINDOW) seen_.erase(seen_.begin(), seen_.upper_bound(ctr - REPLAY_WINDOW));
    }
    return true;
}

// ---------- group calls ----------

static const char *GROUP_RATCHET = "osyr-group ratchet v1";

uint64_t group_kid(uint32_t slot, uint32_t epoch, uint32_t step) {
    return (uint64_t)(slot & 0xffff) << 32 | (uint64_t)(epoch & 0xffff) << 16 | (step & 0xffff);
}

GroupSealer::~GroupSealer() { delete gcm_; wipe(raw_); wipe(salt_); }

bool GroupSealer::set_key(uint32_t epoch, const Bytes &base, const Bytes &salt, uint64_t start_counter) {
    if (base.size() != 32 || salt.size() != 12 || epoch > 0xffff || start_counter >= GROUP_CTR_MAX) return false;
    Bytes raw = base;
    uint64_t step = start_counter / GROUP_STEP;
    for (uint64_t s = 0; s < step; s++) { Bytes nk = hkdf32(raw, GROUP_RATCHET); wipe(raw); raw = nk; }
    Gcm *g = new Gcm(raw);
    delete gcm_;
    gcm_ = g;
    wipe(raw_);
    raw_ = raw;
    wipe(salt_);
    salt_ = salt;
    epoch_ = epoch;
    ctr_ = start_counter;
    step_ = step;
    return true;
}

bool GroupSealer::seal(const uint8_t *frame, size_t n, Bytes &out) {
    out.clear();
    if (!gcm_) return false;
    uint64_t ctr = ctr_;
    if (ctr >= GROUP_CTR_MAX) return false;
    ctr_ = ctr + 1;  // taken first: a counter is never used twice
    uint64_t step = ctr / GROUP_STEP;
    if (step != step_) {
        while (step_ < step) { Bytes nk = hkdf32(raw_, GROUP_RATCHET); wipe(raw_); raw_ = nk; step_++; }
        delete gcm_;
        gcm_ = nullptr;
        gcm_ = new Gcm(raw_);
    }
    Bytes header = frame_header(group_kid(slot_, epoch_, (uint32_t)step), ctr);
    uint8_t iv[12];
    frame_nonce(salt_, ctr, iv);
    Bytes padded;
    if (!pad_unit(frame, n, GROUP_PAD, padded)) return false;
    out = header;
    bool ok = gcm_->seal(iv, header, padded.data(), padded.size(), out);
    wipe(padded);
    if (!ok) { out.clear(); return false; }
    return true;
}

GroupOpener::~GroupOpener() {
    while (!streams_.empty()) drop_stream(streams_.begin());
}

void GroupOpener::drop_stream(std::map<uint64_t, Stream>::iterator it) {
    for (auto &kv : it->second.keys) { delete kv.second.gcm; wipe(kv.second.raw); }
    wipe(it->second.salt);
    streams_.erase(it);
}

bool GroupOpener::add_key(uint32_t slot, uint32_t epoch, const Bytes &base, const Bytes &salt) {
    if (base.size() != 32 || salt.size() != 12 || slot > 0xffff || epoch > 0xffff) return false;
    uint64_t id = (uint64_t)slot << 16 | epoch;
    if (streams_.count(id)) return true;  // (the first key of a slot and epoch stays)
    if (streams_.size() >= GROUP_MAX_STREAMS) return false;
    Stream st;
    st.salt = salt;
    st.keys[0] = Step{base, new Gcm(base)};
    streams_.emplace(id, std::move(st));
    return true;
}

void GroupOpener::retire(uint32_t below_epoch, double at_ms) {
    for (auto &kv : streams_) {
        uint32_t e = (uint32_t)(kv.first & 0xffff);
        if (e < below_epoch && (kv.second.expires < 0 || kv.second.expires > at_ms)) kv.second.expires = at_ms;
    }
}

void GroupOpener::forget(uint32_t slot) {
    for (auto it = streams_.begin(); it != streams_.end();) {
        auto next = std::next(it);
        if ((it->first >> 16) == slot) drop_stream(it);
        it = next;
    }
}

void GroupOpener::forget_all() {
    while (!streams_.empty()) drop_stream(streams_.begin());
}

bool GroupOpener::open(const uint8_t *buf, size_t n, double now_ms, Bytes &out, uint32_t &slot) {
    out.clear();
    for (auto it = streams_.begin(); it != streams_.end();) {  // expired keys are wiped first
        auto next = std::next(it);
        if (it->second.expires >= 0 && it->second.expires <= now_ms) drop_stream(it);
        it = next;
    }
    uint64_t kid, ctr;
    size_t hl;
    if (!parse_frame_header(buf, n, kid, ctr, hl) || n < hl + 16) { dropped.bad++; return false; }
    uint64_t step = kid & 0xffff;
    if (kid >= (1ULL << 48) || ctr >= GROUP_CTR_MAX || step != ctr / GROUP_STEP) { dropped.bad++; return false; }
    uint32_t s = (uint32_t)(kid >> 32), e = (uint32_t)((kid >> 16) & 0xffff);
    auto it = streams_.find((uint64_t)s << 16 | e);
    if (it == streams_.end()) { dropped.nokey++; return false; }
    Stream &st = it->second;
    if (st.highest >= (int64_t)REPLAY_WINDOW && ctr <= (uint64_t)st.highest - REPLAY_WINDOW) { dropped.old++; return false; }
    if (st.seen.count(ctr)) { dropped.replay++; return false; }
    Gcm *gcm = nullptr;
    Step pending{{}, nullptr};
    auto k = st.keys.find(step);
    if (k != st.keys.end()) gcm = k->second.gcm;
    else if (step == st.top + 1) {
        pending.raw = hkdf32(st.keys[st.top].raw, GROUP_RATCHET);
        pending.gcm = new Gcm(pending.raw);
        gcm = pending.gcm;
    } else { dropped.nokey++; return false; }
    uint8_t iv[12];
    frame_nonce(st.salt, ctr, iv);
    Bytes padded;
    bool ok = gcm->open(iv, buf, hl, buf + hl, n - hl, padded) && unpad_unit(padded, GROUP_PAD, out);
    wipe(padded);
    if (!ok) {
        out.clear();
        if (pending.gcm) { delete pending.gcm; wipe(pending.raw); }
        dropped.bad++;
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
    slot = s;
    return true;
}

}  // namespace osyr
