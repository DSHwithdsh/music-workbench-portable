#pragma once

#include "internal.h"
extern "C" {
#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/avutil.h>
}
#include <memory>

namespace mw::local {
template<class T, void (*release)(T**)>
struct Owner {
    void operator()(T* p) const { release(&p); }
};
using Frame = std::unique_ptr<AVFrame, Owner<AVFrame, av_frame_free>>;
using Packet = std::unique_ptr<AVPacket, Owner<AVPacket, av_packet_free>>;
using Codec = std::unique_ptr<AVCodecContext, Owner<AVCodecContext, avcodec_free_context>>;
using Demuxer = std::unique_ptr<AVFormatContext, Owner<AVFormatContext, avformat_close_input>>;
using Muxer = std::unique_ptr<AVFormatContext, decltype(&avformat_free_context)>;

// Access only one already-open descriptor. No filenames, protocols or secondary opens.
class FileIo {
public:
    FileIo(int fd, bool output);
    ~FileIo();
    FileIo(const FileIo&) = delete;
    FileIo& operator=(const FileIo&) = delete;
    void attach(AVFormatContext* context) const;
    Demuxer open(const char* name) const;
private:
    int fd;
    int64_t size;
    int64_t position = 0;
    AVIOContext* io = nullptr;
    static int read(void* state, uint8_t* data, int bytes);
    static int write(void* state, const uint8_t* data, int bytes);
    static int64_t seek(void* state, int64_t offset, int origin);
};
// Accept complete ADTS access units from the HarmonyOS system AAC-LC encoder.
class AacWriter {
public:
    AacWriter(int output, int rate, int channels, int64_t frames);
    void write(const uint8_t* data, int size);
    void finish();
private:
    FileIo file;
    Muxer mux;
    Packet packet;
    AVStream* stream = nullptr;
    int frequencyIndex, channels;
    int64_t total, samples, written = 0;
};

int64_t aacDurationMs(int fd, int64_t fallback);
void verifyAac(int fd, int rate, int channels, int64_t frames, Control& control);
} // namespace mw::local
