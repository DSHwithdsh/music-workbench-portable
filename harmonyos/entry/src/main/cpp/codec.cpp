#include "internal.h"
#include <FLAC/stream_decoder.h>
#include <FLAC/stream_encoder.h>
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <exception>
#include <limits>
#include <memory>

namespace mw {
namespace {
using Byte = uint8_t;

uint32_t little(const Byte* p, unsigned count = 4)
{
    uint32_t v = 0;
    for (unsigned i = 0; i < count; ++i) v |= uint32_t(p[i]) << (i * 8);
    return v;
}

void store(Byte* p, uint32_t v, unsigned count = 4)
{
    for (unsigned i = 0; i < count; ++i) p[i] = static_cast<Byte>(v >> (8 * i));
}

struct Wave {
    uint32_t channels = 0;
    uint32_t rate = 0;
    uint32_t bits = 0;
    int64_t offset = 44;
    int64_t size = 0;
    uint32_t stride() const { return channels * (bits / 8); }
    void validate() const
    {
        require(channels == 1 || channels == 2, "当前无损转码仅支持单声道或双声道");
        require(rate >= 1 && rate <= FLAC__MAX_SAMPLE_RATE, "采样率超出范围");
        require(bits == 8 || bits == 16 || bits == 24 || bits == 32, "仅支持 8、16、24 或 32 位整数采样");
    }
};

Wave readWave(int fd)
{
    Byte header[12];
    readAt(fd, header, sizeof(header), 0);
    require(!std::memcmp(header, "RIFF", 4) && !std::memcmp(header + 8, "WAVE", 4),
            "需要 RIFF/WAVE 格式，暂不支持 RF64");
    const int64_t end = int64_t(little(header + 4)) + 8;
    require(end >= 12 && end <= fileStatus(fd).st_size, "WAV 长度与文件不符");
    Wave wave;
    bool format = false, data = false;
    for (int64_t pos = 12; pos + 8 <= end;) {
        Byte chunk[8];
        readAt(fd, chunk, sizeof(chunk), pos);
        pos += sizeof(chunk);
        const int64_t length = little(chunk + 4);
        require(length <= end - pos, "WAV 数据块已截断");
        if (!std::memcmp(chunk, "fmt ", 4)) {
            require(length >= 16 && !format, "WAV 格式块无效");
            Byte fmt[40]{};
            readAt(fd, fmt, std::min<int64_t>(length, sizeof(fmt)), pos);
            const auto type = little(fmt, 2);
            wave.channels = little(fmt + 2, 2);
            wave.rate = little(fmt + 4);
            wave.bits = little(fmt + 14, 2);
            if (type == 0xfffe) {
                static const Byte pcm[16] = {1,0,0,0,0,0,16,0,128,0,0,170,0,56,155,113};
                require(length >= 40 && little(fmt + 16, 2) >= 22 && little(fmt + 18, 2) == wave.bits &&
                    !std::memcmp(fmt + 24, pcm, 16), "仅支持未压缩的整数 PCM WAV");
                const uint32_t mask = little(fmt + 20);
                require(!mask || mask == (wave.channels == 1 ? 4u : 3u), "暂不支持此 WAV 声道布局");
            } else {
                require(type == 1, "仅支持未压缩的整数 PCM WAV");
            }
            wave.validate();
            require(little(fmt + 12, 2) == wave.stride() && little(fmt + 8) == wave.rate * wave.stride(),
                "WAV 采样块大小无效");
            format = true;
        } else if (!std::memcmp(chunk, "data", 4)) {
            require(!data && length > 0, "WAV 音频数据无效");
            wave.offset = pos;
            wave.size = length;
            data = true;
        }
        pos += length + (length & 1);
    }
    require(format && data && wave.size % wave.stride() == 0, "WAV 缺少完整的采样帧");
    return wave;
}

void waveHeader(int fd, const Wave& wave)
{
    require(wave.size > 0 && wave.size + 36 + (wave.size & 1) <= UINT32_MAX,
        "标准 WAV 超过 4 GiB，请使用较短音频");
    if (fileStatus(fd).st_size == 0) requireScratchSpace(fd, 44 + wave.size + (wave.size & 1));
    Byte header[44]{};
    std::memcpy(header, "RIFF", 4);
    store(header + 4, wave.size + 36 + (wave.size & 1));
    std::memcpy(header + 8, "WAVEfmt ", 8);
    store(header + 16, 16);
    store(header + 20, 1, 2);
    store(header + 22, wave.channels, 2);
    store(header + 24, wave.rate);
    store(header + 28, wave.rate * wave.stride());
    store(header + 32, wave.stride(), 2);
    store(header + 34, wave.bits, 2);
    std::memcpy(header + 36, "data", 4);
    store(header + 40, wave.size);
    writeAt(fd, header, sizeof(header), 0);
    if (wave.size & 1) writeAt(fd, "\0", 1, 44 + wave.size);
}

FILE* stream(int fd, const char* mode)
{
    OwnedFd f(dup(fd));
    require(f.get() >= 0 && lseek(f.get(), 0, SEEK_SET) == 0, "音频不支持随机读取");
    FILE* file = fdopen(f.get(), mode);
    require(file, "无法创建音频流");
    f.release();
    return file;
}

// Convert each boundary once, so adjacent tracks share exactly the same sample index.
// Rounding each duration separately would drop or duplicate samples at non-CD rates.
uint64_t clipRange(Wave& wave, int firstTick, int endTick)
{
    require(firstTick >= 0 && (endTick == -1 || endTick > firstTick), "CUE 分轨区间无效");
    const uint64_t total = wave.size / wave.stride();
    const auto position = [&](int ticks) { return (uint64_t(ticks) * wave.rate + 37) / 75; };
    const uint64_t begin = position(firstTick);
    const uint64_t end = endTick < 0 ? total : position(endTick);
    require(begin < end && end <= total, "CUE 分轨范围超出音频长度");
    wave.size = static_cast<int64_t>((end - begin) * wave.stride());
    return begin;
}

void encode(int fd, int out, int compression, Control& control, int base)
{
    const Wave wave = readWave(fd);
    std::unique_ptr<FLAC__StreamEncoder, decltype(&FLAC__stream_encoder_delete)>
        encoder(FLAC__stream_encoder_new(), FLAC__stream_encoder_delete);
    auto* enc = encoder.get();
    const uint64_t frames = wave.size / wave.stride();
    require(enc && FLAC__stream_encoder_set_verify(enc, true) &&
        FLAC__stream_encoder_set_compression_level(enc, compression) &&
        FLAC__stream_encoder_set_channels(enc, wave.channels) &&
        FLAC__stream_encoder_set_bits_per_sample(enc, wave.bits) &&
        FLAC__stream_encoder_set_sample_rate(enc, wave.rate) &&
        FLAC__stream_encoder_set_total_samples_estimate(enc, frames), "无法配置 FLAC 编码器");
    require(FLAC__stream_encoder_init_FILE(enc, stream(out, "w+b"), nullptr, nullptr) ==
        FLAC__STREAM_ENCODER_INIT_STATUS_OK, "FLAC 编码器不支持此规格");
    constexpr size_t chunk = 8192;
    std::vector<Byte> bytes(chunk * wave.stride());
    std::vector<FLAC__int32> samples(chunk * wave.channels);
    const auto width = wave.bits / 8;
    const int64_t sign = int64_t(1) << (wave.bits - 1);
    for (uint64_t start = 0; start < frames;) {
        control.checkpoint(base + int((54 - base) * start / frames));
        const auto count = std::min<uint64_t>(chunk, frames - start);
        readAt(fd, bytes.data(), count * wave.stride(), wave.offset + start * wave.stride());
        for (size_t i = 0; i < count * wave.channels; ++i) {
            const int64_t value = little(bytes.data() + i * width, width);
            samples[i] = static_cast<int32_t>(width == 1 ? value - 128 :
                (value >= sign ? value - 2 * sign : value));
        }
        require(FLAC__stream_encoder_process_interleaved(enc, samples.data(), count),
            "FLAC 编码失败，请检查音频和剩余空间");
        start += count;
    }
    require(FLAC__stream_encoder_finish(enc), "FLAC 编码校验失败");
}

struct DecodeState {
    int fd;
    Control& control;
    bool comparing;
    bool segment = false;
    int endProgress = 54;
    Wave wave;
    int64_t done = 0;
    bool failed = false;
    std::exception_ptr error;
    std::vector<Byte> data;
    std::vector<Byte> reference;

    DecodeState(int fd, Control& control, bool comparing) : fd(fd), control(control), comparing(comparing) {}
    void consume(const FLAC__FrameHeader& frame, const FLAC__int32* const channels[])
    {
        require(frame.channels == wave.channels && frame.bits_per_sample == wave.bits &&
            frame.sample_rate == wave.rate && frame.blocksize <= FLAC__MAX_BLOCK_SIZE,
            "FLAC 帧的音频参数发生变化");
        uint32_t frames = frame.blocksize;
        if (segment) frames = std::min<int64_t>(frames, (wave.size - done) / wave.stride());
        const size_t count = frames * wave.stride();
        require(count && done + int64_t(count) <= wave.size, "FLAC 帧超出声明长度");
        const int base = comparing ? 56 : 1;
        control.checkpoint(base + int((comparing ? 28 : (segment ? 18 : endProgress - 1)) * done / wave.size));
        data.resize(count);
        const auto width = wave.bits / 8;
        for (uint32_t i = 0; i < frames; ++i) {
            for (uint32_t c = 0; c < wave.channels; ++c) {
                auto sample = static_cast<uint32_t>(channels[c][i]);
                if (width == 1) sample += 128;
                store(data.data() + (i * wave.channels + c) * width, sample, width);
            }
        }
        if (comparing) {
            reference.resize(count);
            readAt(fd, reference.data(), count, wave.offset + done);
            require(data == reference, "音频逐帧比对失败，已停止输出");
        } else {
            writeAt(fd, data.data(), count, wave.offset + done);
        }
        done += count;
    }
};

FLAC__StreamDecoderWriteStatus receive(const FLAC__StreamDecoder*, const FLAC__Frame* frame,
                                      const FLAC__int32* const channels[], void* opaque)
{
    auto& state = *static_cast<DecodeState*>(opaque);
    try {
        state.consume(frame->header, channels);
        return FLAC__STREAM_DECODER_WRITE_STATUS_CONTINUE;
    } catch (...) {
        // Never unwind a C++ exception through libFLAC callbacks.
        state.error = std::current_exception();
        return FLAC__STREAM_DECODER_WRITE_STATUS_ABORT;
    }
}

void decoderError(const FLAC__StreamDecoder*, FLAC__StreamDecoderErrorStatus, void* opaque)
{
    static_cast<DecodeState*>(opaque)->failed = true;
}

void streamInfo(const FLAC__StreamDecoder*, const FLAC__StreamMetadata* metadata, void* opaque)
{
    if (metadata->type != FLAC__METADATA_TYPE_STREAMINFO) return;
    auto& wave = static_cast<DecodeState*>(opaque)->wave;
    const auto& info = metadata->data.stream_info;
    wave.bits = info.bits_per_sample;
    wave.rate = info.sample_rate;
    wave.channels = info.channels;
    wave.size = static_cast<int64_t>(info.total_samples * wave.stride());
}

void decode(int flac, int wave, Control& control, bool comparing, int firstTick = -1, int endTick = -1, int last = 54)
{
    DecodeState state(wave, control, comparing);
    state.segment = firstTick >= 0;
    state.endProgress = last;
    std::unique_ptr<FLAC__StreamDecoder, decltype(&FLAC__stream_decoder_delete)>
        decoder(FLAC__stream_decoder_new(), FLAC__stream_decoder_delete);
    auto* dec = decoder.get();
    require(dec && FLAC__stream_decoder_set_md5_checking(dec, !state.segment), "无法创建 FLAC 解码器");
    require(FLAC__stream_decoder_init_FILE(dec, stream(flac, "rb"), receive, streamInfo, decoderError, &state)
        == FLAC__STREAM_DECODER_INIT_STATUS_OK, "无法打开 FLAC 数据流");
    require(FLAC__stream_decoder_process_until_end_of_metadata(dec) && !state.failed, "FLAC 头已损坏");
    state.wave.validate();
    require(state.wave.size > 0, "FLAC 缺少总采样数");
    if (state.segment) {
        const auto begin = clipRange(state.wave, firstTick, endTick);
        waveHeader(wave, state.wave);
        // libFLAC returns the first partial frame at the exact requested sample.
        bool ok = !begin || FLAC__stream_decoder_seek_absolute(dec, begin);
        while (ok && !state.failed && !state.error && state.done < state.wave.size) {
            if (FLAC__stream_decoder_get_state(dec) == FLAC__STREAM_DECODER_END_OF_STREAM) break;
            ok = FLAC__stream_decoder_process_single(dec);
        }
        if (state.error) std::rethrow_exception(state.error);
        require(ok && !state.failed && state.done == state.wave.size &&
            FLAC__stream_decoder_finish(dec), "FLAC 分轨定位或帧校验失败");
        return;
    }
    if (comparing) {
        const Wave reference = readWave(wave);
        require(reference.channels == state.wave.channels && reference.rate == state.wave.rate &&
                reference.bits == state.wave.bits && reference.size == state.wave.size,
                "音频规格或采样数不一致");
        state.wave.offset = reference.offset;
    } else {
        waveHeader(wave, state.wave);
    }
    const bool complete = FLAC__stream_decoder_process_until_end_of_stream(dec);
    if (state.error) std::rethrow_exception(state.error);
    require(complete && !state.failed && state.done == state.wave.size &&
        FLAC__stream_decoder_finish(dec), "FLAC 数据或完整性校验失败");
}

std::pair<int64_t, int64_t> audioRange(int fd, bool flac)
{
    if (!flac) {
        const Wave wave = readWave(fd);
        return {wave.offset, wave.size};
    }
    const int64_t end = fileStatus(fd).st_size;
    Byte header[4];
    readAt(fd, header, 4, 0);
    require(!std::memcmp(header, "fLaC", 4), "只支持标准 FLAC 标签副本");
    int64_t pos = 4;
    do {
        readAt(fd, header, 4, pos);
        pos += 4 + (header[1] << 16) + (header[2] << 8) + header[3];
        require(pos < end, "FLAC 元数据长度无效");
    } while (!(header[0] & 0x80));
    return {pos, end - pos};
}
} // namespace

void completeWave(const PcmSource& pcm)
{
    Wave wave{pcm.channels, pcm.rate, pcm.bits, 44, pcm.bytes};
    wave.validate();
    require(pcm.offset == 44 && pcm.bytes > 0 && pcm.bytes % wave.stride() == 0, "音频帧未对齐");
    waveHeader(pcm.fd, wave);
}

PcmSource pcmSource(int fd)
{
    const Wave input = readWave(fd);
    return {fd, input.rate, input.channels, input.bits, input.offset, input.size};
}

void extractWave(int source, int output, bool flac, int firstTick, int endTick, Control& control)
{
    require(firstTick >= 0, "CUE 分轨区间无效");
    if (flac) {
        decode(source, output, control, false, firstTick, endTick);
        return;
    }
    Wave clip = readWave(source);
    const int64_t begin = clip.offset + clipRange(clip, firstTick, endTick) * clip.stride();
    clip.offset = 44;
    waveHeader(output, clip);
    std::vector<Byte> data(256 * 1024);
    for (int64_t pos = 0; pos < clip.size;) {
        control.checkpoint(1 + int(18 * pos / clip.size));
        const auto bytes = std::min<int64_t>(clip.size - pos, data.size());
        readAt(source, data.data(), bytes, begin + pos);
        writeAt(output, data.data(), bytes, clip.offset + pos);
        pos += bytes;
    }
}

void encodeFlac(int source, int output, int compression, Control& control, int start)
{
    encode(source, output, compression, control, start);
}

void decodeFlac(int source, int output, int last, Control& control)
{
    decode(source, output, control, false, -1, -1, last);
    control.checkpoint(last);
}

void verifyPcm(int wave, int flac, Control& control)
{
    decode(flac, wave, control, true);
}

void verifyAudioCopy(int source, int output, bool flac, Control& control)
{
    const auto oldRange = audioRange(source, flac);
    const auto newRange = audioRange(output, flac);
    require(oldRange.second == newRange.second, "标签副本的音频长度发生变化");
    std::vector<Byte> oldData(256 * 1024), newData(oldData.size());
    for (int64_t pos = 0; pos < oldRange.second;) {
        control.checkpoint(55 + int(pos * 29 / oldRange.second));
        const auto count = std::min<int64_t>(oldRange.second - pos, oldData.size());
        readAt(source, oldData.data(), count, oldRange.first + pos);
        readAt(output, newData.data(), count, newRange.first + pos);
        require(std::memcmp(oldData.data(), newData.data(), count) == 0, "副本音频发生变化，已停止输出");
        pos += count;
    }
}
} // namespace mw
