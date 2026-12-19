#include "local_media.h"
#include <algorithm>
#include <cstring>

namespace mw {
namespace {
using namespace local;

AVSampleFormat alacSamples(uint32_t bits)
{
    require(bits == 16 || bits == 24, "ALAC 暂支持 16 位和 24 位整数 PCM");
    return bits == 16 ? AV_SAMPLE_FMT_S16P : AV_SAMPLE_FMT_S32P;
}

// The 24-bit ALAC codec uses the high 24 bits of an S32 planar sample.
// Both target machines are little-endian. Work in bytes to preserve full-scale values.
void transfer(AVFrame& frame, uint8_t* interleaved, uint32_t channels, uint32_t bits, bool toEncoder)
{
    const int width = bits / 8;
    const int unit = width == 3 ? 4 : width;
    const int gap = unit - width;
    for (uint32_t ch = 0; ch < channels; ++ch) {
        auto* data = frame.extended_data[ch];
        require(data, "ALAC 声道数据缺失");
        for (int i = 0; i < frame.nb_samples; ++i) {
            auto* pcm = interleaved + (channels * i + ch) * width;
            auto* sample = data + i * unit;
            if (toEncoder) {
                if (gap) *sample = 0;
                std::memcpy(sample + gap, pcm, width);
            } else {
                if (gap) require(*sample == 0, "ALAC 位深与实际数据不一致");
                std::memcpy(pcm, sample + gap, width);
            }
        }
    }
}

void sendSamples(AVCodecContext* codec, AVFormatContext* output, AVStream* stream,
                 AVPacket* packet, AVFrame* frame)
{
    require(avcodec_send_frame(codec, frame) >= 0, "ALAC 编码器拒绝了输入");
    for (;;) {
        const int result = avcodec_receive_packet(codec, packet);
        if (result == AVERROR(EAGAIN) && frame) break;
        if (result == AVERROR_EOF && !frame) break;
        require(result >= 0 && packet->size > 0, "ALAC 编码失败");
        av_packet_rescale_ts(packet, codec->time_base, stream->time_base);
        packet->stream_index = stream->index;
        require(av_interleaved_write_frame(output, packet) >= 0, "ALAC 封装失败");
        av_packet_unref(packet);
    }
}
} // namespace

void encodeAlac(const PcmSource& pcm, int output, Control& control)
{
    require(pcm.channels >= 1 && pcm.channels <= 2 && pcm.rate >= 8000 && pcm.rate <= 192000,
        "ALAC 仅支持 8 至 192 kHz 的单声道和双声道");
    const auto format = alacSamples(pcm.bits);
    const int stride = pcm.channels * (pcm.bits / 8);
    require(pcm.bytes > 0 && pcm.bytes % stride == 0, "ALAC 源采样帧不完整");
    const AVCodec* encoder = avcodec_find_encoder(AV_CODEC_ID_ALAC);
    require(encoder, "缺少 ALAC 编码器");
    FileIo file(output, true);
    AVFormatContext* raw = nullptr;
    const int result = avformat_alloc_output_context2(&raw, nullptr, "ipod", nullptr);
    Muxer mux(raw, avformat_free_context);
    require(result >= 0 && mux, "无法创建 M4A 封装器");
    file.attach(mux.get());
    mux->flags |= AVFMT_FLAG_BITEXACT;
    AVStream* stream = avformat_new_stream(mux.get(), nullptr);
    Codec codec(avcodec_alloc_context3(encoder));
    Frame frame(av_frame_alloc());
    Packet packet(av_packet_alloc());
    require(stream && codec && frame && packet, "无法准备 ALAC 编码缓存");
    codec->sample_fmt = format;
    codec->sample_rate = static_cast<int>(pcm.rate);
    codec->bits_per_raw_sample = pcm.bits;
    codec->time_base = {1, codec->sample_rate};
    av_channel_layout_default(&codec->ch_layout, pcm.channels);
    codec->flags |= AV_CODEC_FLAG_GLOBAL_HEADER | AV_CODEC_FLAG_BITEXACT;
    require(avcodec_open2(codec.get(), encoder, nullptr) >= 0 && codec->frame_size > 0 &&
        codec->frame_size <= 65536, "无法启动 ALAC 编码器");
    stream->time_base = codec->time_base;
    require(avcodec_parameters_from_context(stream->codecpar, codec.get()) >= 0 &&
        avformat_write_header(mux.get(), nullptr) >= 0, "无法创建 ALAC 音轨");
    frame->format = format;
    frame->sample_rate = codec->sample_rate;
    frame->nb_samples = codec->frame_size;
    require(av_channel_layout_copy(&frame->ch_layout, &codec->ch_layout) >= 0 &&
        av_frame_get_buffer(frame.get(), 0) >= 0, "无法分配 ALAC 采样帧");
    std::vector<uint8_t> data(stride * codec->frame_size);
    const int first = std::max(1, control.percent());
    for (int64_t pos = 0; pos < pcm.bytes;) {
        control.checkpoint(first + static_cast<int>((67 - first) * pos / pcm.bytes));
        const int count = static_cast<int>(std::min<int64_t>(data.size(), pcm.bytes - pos));
        readAt(pcm.fd, data.data(), count, pcm.offset + pos);
        require(av_frame_make_writable(frame.get()) >= 0, "无法准备下一帧");
        frame->nb_samples = count / stride;
        frame->pts = pos / stride;
        transfer(*frame, data.data(), pcm.channels, pcm.bits, true);
        sendSamples(codec.get(), mux.get(), stream, packet.get(), frame.get());
        pos += count;
    }
    sendSamples(codec.get(), mux.get(), stream, packet.get(), nullptr);
    require(av_write_trailer(mux.get()) >= 0, "无法完成 M4A 封装");
    avio_flush(mux->pb);
    require(mux->pb->error >= 0, "ALAC 写入未完成，请检查剩余空间");
}

void decodeAlac(int input, int wave, bool compare, int first, int last, Control& control)
{
    FileIo file(input, false);
    Demuxer demux = file.open("mov");
    AVStream* audio = nullptr;
    for (uint32_t i = 0; i < demux->nb_streams; ++i) {
        auto* stream = demux->streams[i];
        if (stream->disposition & AV_DISPOSITION_ATTACHED_PIC) continue;
        require(!audio && stream->codecpar->codec_type == AVMEDIA_TYPE_AUDIO &&
            stream->codecpar->codec_id == AV_CODEC_ID_ALAC, "需要只有一条 ALAC 音轨的 M4A");
        audio = stream;
    }
    require(audio && audio->duration > 0, "缺少 ALAC 音轨长度");
    const AVCodec* decoder = avcodec_find_decoder(AV_CODEC_ID_ALAC);
    require(decoder, "缺少 ALAC 解码器");
    Codec codec(avcodec_alloc_context3(decoder));
    Frame frame(av_frame_alloc());
    Packet packet(av_packet_alloc());
    require(codec && frame && packet, "无法分配 ALAC 解码缓存");
    codec->err_recognition = AV_EF_EXPLODE;
    require(avcodec_parameters_to_context(codec.get(), audio->codecpar) >= 0 &&
        avcodec_open2(codec.get(), decoder, nullptr) >= 0, "无法打开 ALAC 音轨");
    const int rate = codec->sample_rate;
    const int channels = codec->ch_layout.nb_channels;
    const int bits = codec->bits_per_raw_sample;
    const auto format = alacSamples(bits);
    require(rate >= 8000 && rate <= 192000 && channels >= 1 && channels <= 2, "不支持此 ALAC 采样率或声道");
    const int stride = channels * (bits / 8);
    const int64_t samples = av_rescale_q(audio->duration, audio->time_base, {1, rate});
    require(samples > 0 && samples <= (UINT32_MAX - 37) / stride, "ALAC 采样数无效或超过 WAV 长度限制");
    const int64_t length = samples * stride;
    if (!compare) requireScratchSpace(wave, length + 44);
    PcmSource pcm{wave, static_cast<uint32_t>(rate), static_cast<uint32_t>(channels),
        static_cast<uint32_t>(bits), 44, length};
    if (compare) {
        pcm = pcmSource(wave);
        require(pcm.rate == static_cast<uint32_t>(rate) && pcm.channels == static_cast<uint32_t>(channels) &&
                pcm.bits == static_cast<uint32_t>(bits) && pcm.bytes == length,
                "ALAC 规格或采样数不一致");
    }
    std::vector<uint8_t> data, reference;
    int64_t pos = 0;
    auto receive = [&](bool atEnd) {
        for (;;) {
            const int result = avcodec_receive_frame(codec.get(), frame.get());
            if (result == AVERROR(EAGAIN) && !atEnd) break;
            if (result == AVERROR_EOF && atEnd) break;
            require(result >= 0 && frame->nb_samples > 0 && frame->nb_samples <= 65536 &&
                frame->format == format && frame->sample_rate == rate &&
                frame->ch_layout.nb_channels == channels && !frame->decode_error_flags &&
                !(frame->flags & AV_FRAME_FLAG_CORRUPT), "ALAC 采样帧已损坏或规格发生改变");
            const int bytes = frame->nb_samples * stride;
            require(bytes <= length - pos, "ALAC 采样数超过音轨声明");
            control.checkpoint(first + static_cast<int>((last - first) * pos / length));
            data.resize(bytes);
            transfer(*frame, data.data(), channels, bits, false);
            if (compare) {
                reference.resize(bytes);
                readAt(wave, reference.data(), bytes, pcm.offset + pos);
                require(reference == data, "ALAC 逐样本校验失败");
            } else {
                writeAt(wave, data.data(), bytes, pcm.offset + pos);
            }
            pos += bytes;
            av_frame_unref(frame.get());
        }
    };
    for (;;) {
        const int result = av_read_frame(demux.get(), packet.get());
        if (result == AVERROR_EOF) break;
        require(result >= 0, "读取 ALAC 音轨失败");
        if (packet->stream_index == audio->index) {
            require(!av_packet_get_side_data(packet.get(), AV_PKT_DATA_ENCRYPTION_INFO, nullptr),
                "仅支持未加密的本地 ALAC");
            require(packet->size > 0 && !(packet->flags & AV_PKT_FLAG_CORRUPT) &&
                avcodec_send_packet(codec.get(), packet.get()) >= 0, "ALAC 数据包已损坏");
            receive(false);
        }
        av_packet_unref(packet.get());
    }
    require(avcodec_send_packet(codec.get(), nullptr) >= 0, "无法完成 ALAC 解码");
    receive(true);
    require(pos == length && demux->pb->error >= 0, "ALAC 音轨不完整");
    if (!compare) completeWave(pcm);
    control.checkpoint(last);
}
} // namespace mw
