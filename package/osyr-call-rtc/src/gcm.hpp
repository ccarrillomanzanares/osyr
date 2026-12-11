// osyr-call-rtc: one OpenSSL AES-256-GCM key, for voice (framecrypt.cpp) and video (videocrypt.cpp) frames.
// Internal to the helper: the definition behind the forward declaration in framecrypt.hpp.
#pragma once

#include "framecrypt.hpp"

#include <openssl/crypto.h>
#include <openssl/evp.h>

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

}  // namespace osyr
