#include "local_media.h"
extern "C" {
#include <libavutil/opt.h>
#include <libavutil/intreadwrite.h>
}
#include <algorithm>
#include <cstring>

namespace mw::local {
namespace {
int64_t packedSamples(int64_t frames)
{
    // The tested PC encoders delay the audio by one AAC-LC access unit.
    require(frames > 0 && frames <= UINT32_MAX, "AAC 输入采样数无效");
    return ((frames + 1023) / 1024 + 1) * 1024;
}
} // namespace

AacWriter::AacWriter(int output, int rate, int channels, int64_t frames)
    : file(output, true), mux(nullptr, avformat_free_context), packet(av_packet_alloc()),
      frequencyIndex(rate == 44100 ? 4 : 3), channels(channels), total(packedSamples(frames)), samples(frames)
{
    require((rate == 44100 || rate == 48000) && (channels == 1 || channels == 2),
        "AAC 仅支持 44.1 或 48 kHz 单声道或双声道");
    AVFormatContext* raw = nullptr;
    const auto result = avformat_alloc_output_context2(&raw, nullptr, "ipod", nullptr);
    mux.reset(raw);
    require(result >= 0 && mux && packet, "无法创建 AAC 封装器");
    file.attach(mux.get());
    mux->flags |= AVFMT_FLAG_BITEXACT;
    require(av_opt_set_int(mux->priv_data, "use_editlist", 1, 0) >= 0, "无法设置 M4A 播放范围");
    stream = avformat_new_stream(mux.get(), nullptr);
    require(stream && av_opt_set_int(mux->priv_data, "movie_timescale", rate, 0) >= 0, "无法设置 M4A 时基");
    auto* codec = stream->codecpar;
    codec->codec_type = AVMEDIA_TYPE_AUDIO;
    codec->codec_id = AV_CODEC_ID_AAC;
    codec->profile = AV_PROFILE_AAC_LOW;
    codec->sample_rate = rate;
    codec->frame_size = 1024;
    codec->initial_padding = 1024;
    av_channel_layout_default(&codec->ch_layout, channels);
    // MPEG-4 AudioSpecificConfig for the verified LC profile.
    codec->extradata = static_cast<uint8_t*>(av_mallocz(2 + AV_INPUT_BUFFER_PADDING_SIZE));
    require(codec->extradata, "无法分配 AAC 配置");
    codec->extradata_size = 2;
    codec->extradata[0] = (2 << 3) | (frequencyIndex >> 1);
    codec->extradata[1] = ((frequencyIndex & 1) << 7) | (channels << 3);
    stream->time_base = {1, rate};
    require(avformat_write_header(mux.get(), nullptr) >= 0 && stream->time_base.num == 1 &&
        stream->time_base.den == rate, "无法创建 AAC 音轨");
}

void AacWriter::write(const uint8_t* data, int size)
{
    while (size > 0 && written < total) {
        require(size >= 7 && data[0] == 0xff && (data[1] & 0xf6) == 0xf0 &&
            (data[2] >> 6) == 1 && ((data[2] >> 2) & 15) == frequencyIndex &&
            (((data[2] & 1) << 2) | (data[3] >> 6)) == channels && (data[6] & 3) == 0,
            "系统 AAC 帧格式不符合预期");
        const int header = (data[1] & 1) ? 7 : 9;
        const int bytes = ((data[3] & 3) << 11) | (data[4] << 3) | (data[5] >> 5);
        require(bytes <= size && bytes > header, "系统 AAC 帧长度无效");
        require(av_new_packet(packet.get(), bytes - header) >= 0, "无法分配 AAC 缓存");
        std::memcpy(packet->data, data + header, bytes - header);
        packet->stream_index = stream->index;
        // Retain every encoded byte. The edit list moves the first access
        // unit into decoder pre-roll and sets the last partial duration.
        packet->pts = written - 1024;
        packet->dts = packet->pts;
        packet->duration = std::min<int64_t>(1024, samples - packet->pts);
        packet->flags = AV_PKT_FLAG_KEY;
        require(av_interleaved_write_frame(mux.get(), packet.get()) >= 0, "无法写入 AAC 音轨");
        written += 1024;
        size -= bytes;
        data += bytes;
    }
}

void AacWriter::finish()
{
    require(written == total, "AAC 样本数校验失败");
    require(av_write_trailer(mux.get()) >= 0, "M4A 封装未完成");
    avio_flush(mux->pb);
    require(mux->pb->error >= 0, "AAC 写入未完成，请检查剩余空间");
}

// TagLib can report the media duration including pre-roll. Prefer the
// presentation timeline when a single AAC track has a usable MP4 edit list.
int64_t aacDurationMs(int fd, int64_t fallback)
{
    try {
        FileIo io(fd, false);
        const auto input = io.open("mov");
        const AVStream* audio = nullptr;
        for (uint32_t i = 0; i < input->nb_streams; ++i) {
            const auto* stream = input->streams[i];
            if (stream->disposition & AV_DISPOSITION_ATTACHED_PIC) continue;
            if (audio || stream->codecpar->codec_id != AV_CODEC_ID_AAC) return fallback;
            audio = stream;
        }
        if (audio && audio->duration > 0 && audio->time_base.num > 0 && audio->time_base.den > 0) {
            const auto ms = av_rescale_q(audio->duration, audio->time_base, AVRational{1, 1000});
            if (ms > 0 && ms <= INT32_MAX) return ms;
        }
    } catch (const std::exception&) {
        // Metadata is still usable for files that the narrow MOV reader cannot parse.
    }
    return fallback;
}

void verifyAac(int fd, int rate, int channels, int64_t frames, Control& control)
{
    const int64_t total = packedSamples(frames);
    FileIo io(fd, false);
    auto input = io.open("mov");
    AVStream* stream = nullptr;
    for (uint32_t i = 0; i < input->nb_streams; ++i) {
        auto* current = input->streams[i];
        if (current->disposition & AV_DISPOSITION_ATTACHED_PIC) continue;
        require(!stream && current->codecpar->codec_id == AV_CODEC_ID_AAC, "AAC 音轨规格不符");
        stream = current;
    }
    require(stream && stream->time_base.num == 1 && stream->time_base.den == rate &&
        stream->codecpar->sample_rate == rate && stream->codecpar->ch_layout.nb_channels == channels &&
        stream->start_time == 0 && stream->duration == frames && stream->nb_frames == total / 1024, "AAC 时长或帧数不完整");
    Packet packet(av_packet_alloc());
    require(!!packet, "无法分配 AAC 复核缓存");
    int64_t seen = 0;
    for (;;) {
        const auto result = av_read_frame(input.get(), packet.get());
        if (result == AVERROR_EOF) break;
        require(result >= 0, "AAC 回读失败");
        if (packet->stream_index == stream->index) {
            control.checkpoint(82 + static_cast<int>(seen * 2 / total));
            require(packet->pts == seen - 1024 && packet->dts == packet->pts &&
                packet->duration == std::min<int64_t>(1024, frames - packet->pts) && packet->size > 0 &&
                !(packet->flags & AV_PKT_FLAG_CORRUPT), "AAC 时间戳或帧数据异常");
            if (seen == 0) {
                size_t size = 0;
                const auto* skip = av_packet_get_side_data(packet.get(), AV_PKT_DATA_SKIP_SAMPLES, &size);
                require(skip && size >= 10 && AV_RL32(skip) == 1024, "AAC 起始补偿不完整");
            }
            seen += 1024;
        }
        av_packet_unref(packet.get());
    }
    require(seen == total && input->pb->error >= 0, "AAC 尾帧缺失，已停止输出");
}
} // namespace mw::local
