// Audio devices of osyr-call-rtc (see audio.hpp).
#include "audio.hpp"

#include <chrono>
#include <cmath>
#include <cstdio>
#include <stdexcept>
#include <thread>
#include <vector>

#ifdef OSYR_RTC_PULSE
#include <pulse/error.h>
#include <pulse/simple.h>
#endif

namespace osyr {

static constexpr int RATE = 48000;

// ---------- file / tone (tests) ----------

class Pacer {  // wakes every n samples of real time
public:
    void wait(int n) {
        auto now = std::chrono::steady_clock::now();
        if (!started_) { next_ = now; started_ = true; }
        next_ += std::chrono::microseconds((int64_t)n * 1000000 / RATE);
        if (next_ > now) std::this_thread::sleep_until(next_);
        else if (now - next_ > std::chrono::milliseconds(200)) next_ = now;  // fell far behind: do not burst
    }

private:
    bool started_ = false;
    std::chrono::steady_clock::time_point next_;
};

class FileIn : public AudioIn {
public:
    FileIn(const std::string &path, double hz) : hz_(hz) {
        if (!path.empty()) {
            FILE *f = std::fopen(path.c_str(), "rb");
            if (!f) throw std::runtime_error("cannot open the input file");
            int16_t b[4096];
            size_t k;
            while ((k = std::fread(b, 2, 4096, f)) > 0) data_.insert(data_.end(), b, b + k);
            std::fclose(f);
            if (data_.empty()) throw std::runtime_error("empty input file");
        }
    }
    bool read(int16_t *pcm, int n) override {
        pacer_.wait(n);
        for (int i = 0; i < n; i++, pos_++) {
            if (!data_.empty()) pcm[i] = data_[pos_ % data_.size()];
            else if (hz_ > 0) pcm[i] = (int16_t)std::lround(10000.0 * std::sin(2 * M_PI * hz_ * (double)pos_ / RATE));
            else pcm[i] = 0;
        }
        return true;
    }

private:
    std::vector<int16_t> data_;
    double hz_;
    uint64_t pos_ = 0;
    Pacer pacer_;
};

class FileOut : public AudioOut {
public:
    explicit FileOut(const std::string &path) {
        if (!path.empty() && !(f_ = std::fopen(path.c_str(), "wb"))) throw std::runtime_error("cannot open the output file");
    }
    ~FileOut() override { if (f_) std::fclose(f_); }
    bool write(const int16_t *pcm, int n) override {
        pacer_.wait(n);
        if (f_) { std::fwrite(pcm, 2, (size_t)n, f_); std::fflush(f_); }
        return true;
    }

private:
    FILE *f_ = nullptr;
    Pacer pacer_;
};

// ---------- PulseAudio / PipeWire ----------

#ifdef OSYR_RTC_PULSE
static const pa_sample_spec SPEC = {PA_SAMPLE_S16LE, RATE, 1};

class PulseIn : public AudioIn {
public:
    explicit PulseIn(const std::string &dev) {
        pa_buffer_attr a;
        a.maxlength = (uint32_t)-1; a.tlength = (uint32_t)-1; a.prebuf = (uint32_t)-1; a.minreq = (uint32_t)-1;
        a.fragsize = 960 * 2;  // 20 ms
        int err = 0;
        s_ = pa_simple_new(nullptr, "osyr-call-rtc", PA_STREAM_RECORD, dev.empty() ? nullptr : dev.c_str(),
                           "private call microphone", &SPEC, nullptr, &a, &err);
        if (!s_) throw std::runtime_error(std::string("microphone: ") + pa_strerror(err));
    }
    ~PulseIn() override { pa_simple_free(s_); }
    bool read(int16_t *pcm, int n) override {
        int err = 0;
        return pa_simple_read(s_, pcm, (size_t)n * 2, &err) == 0;
    }

private:
    pa_simple *s_;
};

class PulseOut : public AudioOut {
public:
    explicit PulseOut(const std::string &dev) {
        pa_buffer_attr a;
        a.maxlength = (uint32_t)-1; a.prebuf = (uint32_t)-1; a.minreq = (uint32_t)-1; a.fragsize = (uint32_t)-1;
        a.tlength = 960 * 2 * 3;  // 60 ms in the server: the playout buffer does the rest
        int err = 0;
        s_ = pa_simple_new(nullptr, "osyr-call-rtc", PA_STREAM_PLAYBACK, dev.empty() ? nullptr : dev.c_str(),
                           "private call", &SPEC, nullptr, &a, &err);
        if (!s_) throw std::runtime_error(std::string("loudspeaker: ") + pa_strerror(err));
    }
    ~PulseOut() override { pa_simple_free(s_); }
    bool write(const int16_t *pcm, int n) override {
        int err = 0;
        return pa_simple_write(s_, pcm, (size_t)n * 2, &err) == 0;
    }

private:
    pa_simple *s_;
};
#endif

std::unique_ptr<AudioIn> open_audio_in(const AudioOptions &o) {
    if (o.backend == "file") return std::make_unique<FileIn>(o.in_file, o.tone_hz);
#ifdef OSYR_RTC_PULSE
    if (o.backend == "pulse") return std::make_unique<PulseIn>(o.mic);
#endif
    throw std::runtime_error("unknown audio backend");
}

std::unique_ptr<AudioOut> open_audio_out(const AudioOptions &o) {
    if (o.backend == "file") return std::make_unique<FileOut>(o.out_file);
#ifdef OSYR_RTC_PULSE
    if (o.backend == "pulse") return std::make_unique<PulseOut>(o.speaker);
#endif
    throw std::runtime_error("unknown audio backend");
}

}  // namespace osyr
