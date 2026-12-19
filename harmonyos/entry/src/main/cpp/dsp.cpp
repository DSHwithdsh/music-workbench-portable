#include "local_media.h"
extern "C" {
#include <libavutil/opt.h>
#include <libswresample/swresample.h>
}
#include <algorithm>
#include <cstring>

namespace mw {
namespace {
AVSampleFormat packed(uint32_t bits)
{
    if (bits == 8) return AV_SAMPLE_FMT_U8;
    if (bits == 16) return AV_SAMPLE_FMT_S16;
    require(bits == 24 || bits == 32, "此位深无法重采样");
    return AV_SAMPLE_FMT_S32;
}

using Converter = std::unique_ptr<SwrContext, local::Owner<SwrContext, swr_free>>;

Converter makeConverter(const PcmSource& input, const PcmSource& output)
{
    AVChannelLayout layout{};
    av_channel_layout_default(&layout, input.channels);
    SwrContext* context = nullptr;
    const int result = swr_alloc_set_opts2(&context, &layout, packed(output.bits), output.rate,
        &layout, packed(input.bits), input.rate, 0, nullptr);
    av_channel_layout_uninit(&layout);
    Converter owner(context);
    require(result >= 0 && context, "无法创建重采样器");
    if (input.bits > output.bits) {
        require(av_opt_set_int(context, "output_sample_bits", output.bits, 0) >= 0 &&
            av_opt_set_int(context, "dither_method", SWR_DITHER_TRIANGULAR, 0) >= 0,
            "无法配置降低位深所需的三角抖动");
    }
    require(swr_init(context) >= 0, "无法配置输入输出音频规格");
    return owner;
}

// WAV uses packed, little-endian 24-bit integers. libswresample uses the
// upper three bytes of an S32 sample. Expand backwards and pack forwards.
void unpack24(uint8_t* bytes, size_t samples)
{
    while (samples) {
        const auto i = --samples;
        std::memmove(bytes + 4 * i + 1, bytes + 3 * i, 3);
        bytes[4 * i] = 0;
    }
}

void pack24(uint8_t* bytes, size_t samples)
{
    for (size_t i = 0; i < samples; ++i) {
        std::memmove(bytes + 3 * i, bytes + 4 * i + 1, 3);
    }
}
} // namespace

void convertPcm(const PcmSource& input, int fd, uint32_t rate, uint32_t bits, Control& control)
{
    require(input.rate >= 8000 && input.rate <= 192000 && rate >= 8000 && rate <= 192000 &&
        (input.channels == 1 || input.channels == 2), "采样率调整支持 8–192 kHz 单声道或双声道");
    PcmSource output{fd, rate, input.channels, bits, 44, 0};
    auto converter = makeConverter(input, output);
    const int inStride = input.channels * (input.bits / 8);
    const int outStride = input.channels * (bits / 8);
    const int64_t frames = input.bytes / inStride;
    const int64_t expected = (frames * rate + input.rate - 1) / input.rate;
    require(expected > 0 && expected * outStride + 37 <= UINT32_MAX,
        "重采样后的标准 WAV 超过 4 GiB");
    requireScratchSpace(fd, 44 + expected * outStride + ((expected * outStride) & 1));
    constexpr int chunk = 8192;
    std::vector<uint8_t> source(chunk * input.channels * 4);
    std::vector<uint8_t> target;
    const int start = std::max(1, control.percent());
    int64_t pos = 0;
    for (;;) {
        control.checkpoint(start + static_cast<int>((34 - start) * pos / frames));
        const int count = static_cast<int>(std::min<int64_t>(chunk, frames - pos));
        if (count) {
            readAt(input.fd, source.data(), count * inStride, input.offset + pos * inStride);
            if (input.bits == 24) unpack24(source.data(), count * input.channels);
        }
        const int bound = swr_get_out_samples(converter.get(), count);
        require(bound >= 0 && bound <= 262144, "重采样缓冲区大小异常");
        const int capacity = std::max(bound, 64);
        target.resize(capacity * input.channels * 4);
        const uint8_t* samples = source.data();
        uint8_t* converted = target.data();
        const int received = swr_convert(converter.get(), &converted, capacity, count ? &samples : nullptr, count);
        require(received >= 0 && received <= capacity, "重采样处理失败");
        if (!count && !received) break;
        if (bits == 24) pack24(target.data(), received * input.channels);
        const int length = received * outStride;
        require(output.bytes + length <= expected * outStride, "重采样结果超出预期长度");
        writeAt(fd, target.data(), length, output.offset + output.bytes);
        output.bytes += length;
        pos += count;
    }
    require(output.bytes > 0 && output.bytes / outStride >= expected - 1,
        "重采样结果缺少采样帧，请尝试保留原规格");
    completeWave(output);
    control.checkpoint(35);
}
} // namespace mw
