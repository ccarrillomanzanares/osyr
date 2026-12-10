// OSYR private calls: microphone and loudspeaker of osyr-call-rtc, 48 kHz mono 16-bit, blocks of 20 ms.
//
//   pulse  PulseAudio's simple API (on OSYR it is PipeWire's pipewire-pulse). OSYR passes the echo-cancelled
//          nodes of call-echo-cancel.conf (--mic osyr-call-source --speaker osyr-call-sink); left out, the
//          default devices. read()/write() block, so the device's clock paces the call.
//   file   tests: the microphone is a raw s16le file read in a loop (or a tone, --tone HZ, or silence), the
//          loudspeaker a raw s16le file (or nothing); paced by the system clock.
#pragma once

#include <cstdint>
#include <memory>
#include <string>

namespace osyr {

class AudioIn {
public:
    virtual ~AudioIn() = default;
    virtual bool read(int16_t *pcm, int n) = 0;  // blocks until n samples; false on a device error
};

class AudioOut {
public:
    virtual ~AudioOut() = default;
    virtual bool write(const int16_t *pcm, int n) = 0;  // blocks while the device is full
};

struct AudioOptions {
    std::string backend = "pulse";  // pulse | file
    std::string mic, speaker;       // pulse device names (empty: default)
    std::string in_file, out_file;  // file backend
    double tone_hz = 0;             // file backend without in_file: a tone (0: silence)
};

// Both throw std::runtime_error with a short reason when the device cannot be opened.
std::unique_ptr<AudioIn> open_audio_in(const AudioOptions &o);
std::unique_ptr<AudioOut> open_audio_out(const AudioOptions &o);

}  // namespace osyr
