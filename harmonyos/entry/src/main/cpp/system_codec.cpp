#include "local_media.h"
#include <multimedia/native_audio_channel_layout.h>
#include <multimedia/player_framework/native_avbuffer.h>
#include <multimedia/player_framework/native_avcapability.h>
#include <multimedia/player_framework/native_avcodec_audiocodec.h>
#include <multimedia/player_framework/native_avcodec_base.h>
#include <multimedia/player_framework/native_avformat.h>
#include <algorithm>
#include <cstring>
#include <memory>

namespace mw {
int availableEncoders()
{
    int result = 0;
    if (OH_AVCodec_GetCapability(OH_AVCODEC_MIMETYPE_AUDIO_AAC, true)) result |= 1;
    if (OH_AVCodec_GetCapability(OH_AVCODEC_MIMETYPE_AUDIO_MPEG, true)) result |= 2;
    return result;
}

namespace {
using Format = std::unique_ptr<OH_AVFormat, decltype(&OH_AVFormat_Destroy)>;
using Codec = std::unique_ptr<OH_AVCodec, decltype(&OH_AudioCodec_Destroy)>;
void check(OH_AVErrCode result, const char* message)
{
    if (result != AV_ERR_OK) {
        throw std::runtime_error(std::string(message) + " (" + std::to_string(result) + ")");
    }
}

class PacketWriter {
public:
    PacketWriter(int fd, const PcmSource& input, bool aac) : destination(fd)
    {
        if (aac) muxer = std::make_unique<local::AacWriter>(fd, input.rate, input.channels,
            input.bytes / (input.channels * 2));
    }

    void write(const uint8_t* data, int32_t size)
    {
        if (muxer) {
            muxer->write(data, size);
        } else {
            writeAt(destination, data, size, written);
            written += size;
        }
    }

    void finish(const PcmSource& input, Control& control)
    {
        if (muxer) {
            muxer->finish();
        } else {
            require(written > 0, "未收到 MP3 编码数据");
            finishMp3(destination, input.rate, input.channels, input.bytes / (input.channels * 2), control);
        }
    }
private:
    int destination;
    std::unique_ptr<local::AacWriter> muxer;
    int64_t written = 0;
};

bool feed(OH_AVCodec* codec, const PcmSource& input, int block, int64_t total, int64_t& position, bool& sentEnd)
{
    uint32_t index = 0;
    const auto result = OH_AudioCodec_QueryInputBuffer(codec, &index, 1000);
    if (result == AV_ERR_TRY_AGAIN_LATER) return false;
    check(result, "无法取得编码输入");
    auto* buffer = OH_AudioCodec_GetInputBuffer(codec, index);
    const int stride = 2 * input.channels;
    const int32_t size = static_cast<int32_t>(std::min<int64_t>(total - position, block));
    require(buffer && OH_AVBuffer_GetCapacity(buffer) >= size, "系统编码输入缓冲区不足");
    if (size) {
        auto* ptr = OH_AVBuffer_GetAddr(buffer);
        require(ptr, "无法访问编码缓冲区");
        const int actual = static_cast<int>(std::clamp<int64_t>(input.bytes - position, 0, size));
        if (actual) readAt(input.fd, ptr, actual, input.offset + position);
        if (actual < size) std::memset(ptr + actual, 0, size - actual);
    }
    sentEnd = size == 0;
    const OH_AVCodecBufferAttr attr{(position / stride) * 1000000 / input.rate, size, 0,
        sentEnd ? AVCODEC_BUFFER_FLAGS_EOS : AVCODEC_BUFFER_FLAGS_NONE};
    check(OH_AVBuffer_SetBufferAttr(buffer, &attr), "无法设置音频时间戳");
    check(OH_AudioCodec_PushInputBuffer(codec, index), "提交编码数据失败");
    position += size;
    return true;
}

bool drain(OH_AVCodec* codec, PacketWriter& writer, bool& ended, bool wait)
{
    uint32_t index = 0;
    const auto result = OH_AudioCodec_QueryOutputBuffer(codec, &index, wait ? 3000 : 0);
    if (result == AV_ERR_TRY_AGAIN_LATER || result == AV_ERR_STREAM_CHANGED) return false;
    check(result, "无法取得编码输出");
    auto* buffer = OH_AudioCodec_GetOutputBuffer(codec, index);
    OH_AVCodecBufferAttr attr{};
    require(buffer && OH_AVBuffer_GetBufferAttr(buffer, &attr) == AV_ERR_OK, "无法读取系统编码结果");
    ended = (attr.flags & AVCODEC_BUFFER_FLAGS_EOS) != 0;
    // On PC API 26 the EOS marker can repeat the previous size and expose stale data.
    if (!ended && attr.size > 0 && (attr.flags & AVCODEC_BUFFER_FLAGS_CODEC_DATA) == 0) {
        const auto* ptr = OH_AVBuffer_GetAddr(buffer);
        require(ptr && attr.offset >= 0 && int64_t(attr.offset) + attr.size <= OH_AVBuffer_GetCapacity(buffer),
            "系统编码结果长度异常");
        writer.write(ptr + attr.offset, attr.size);
    }
    check(OH_AudioCodec_FreeOutputBuffer(codec, index), "无法释放编码输出");
    return true;
}
} // namespace

void encodeSystem(const PcmSource& input, int output, bool aac, int kbps, Control& control)
{
    require(input.bits == 16 && (input.channels == 1 || input.channels == 2) &&
        (input.rate == 44100 || input.rate == 48000) && input.bytes > 0,
        "系统编码仅支持 16 位、44.1 或 48 kHz 单声道或双声道");
    const char* mime = aac ? OH_AVCODEC_MIMETYPE_AUDIO_AAC : OH_AVCODEC_MIMETYPE_AUDIO_MPEG;
    Codec encoder(OH_AudioCodec_CreateByMime(mime, true), OH_AudioCodec_Destroy);
    Format format(OH_AVFormat_CreateAudioFormat(mime, input.rate, input.channels), OH_AVFormat_Destroy);
    require(encoder && format, "当前设备未提供该编码器");
    require(OH_AVFormat_SetIntValue(format.get(), OH_MD_KEY_ENABLE_SYNC_MODE, 1) &&
        OH_AVFormat_SetIntValue(format.get(), OH_MD_KEY_AUDIO_SAMPLE_FORMAT, SAMPLE_S16LE) &&
        OH_AVFormat_SetLongValue(format.get(), OH_MD_KEY_CHANNEL_LAYOUT,
            input.channels == 1 ? CH_LAYOUT_MONO : CH_LAYOUT_STEREO) &&
        OH_AVFormat_SetLongValue(format.get(), OH_MD_KEY_BITRATE, kbps * 1000) &&
        (!aac || OH_AVFormat_SetIntValue(format.get(), OH_MD_KEY_PROFILE, AAC_PROFILE_LC)),
        "无法设置系统编码参数");
    auto* codec = encoder.get();
    check(OH_AudioCodec_Configure(codec, format.get()), "系统不支持此声道或码率组合");
    check(OH_AudioCodec_Prepare(codec), "系统编码准备失败");
    PacketWriter writer(output, input, aac);
    check(OH_AudioCodec_Start(codec), "系统编码启动失败");
    const int base = control.percent() + 1;
    bool sentEnd = false;
    bool ended = false;
    int idle = 0;
    // Flush the encoder delay with silence before EOS. Keep only the required
    // number of complete access units, even on codecs that do not drain at EOS.
    const int block = (aac ? 1024 : 1152) * 2 * input.channels;
    const int64_t total = ((input.bytes + block - 1) / block + (aac ? 2 : 4)) * block;
    int64_t position = 0;
    while (!ended) {
        control.checkpoint(base + static_cast<int>((80 - base) * position / total));
        const bool pushed = !sentEnd && feed(codec, input, block, total, position, sentEnd);
        const bool popped = drain(codec, writer, ended, !pushed);
        if (pushed || popped) idle = 0;
        else require(++idle < 3000, "等待系统编码超时");
    }
    require(sentEnd && position == total, "系统编码提前结束");
    check(OH_AudioCodec_Stop(codec), "系统编码未正常结束");
    writer.finish(input, control);
}
} // namespace mw
