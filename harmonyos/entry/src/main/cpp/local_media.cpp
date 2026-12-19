#include "local_media.h"
#include <algorithm>
#include <cerrno>
#include <cstring>
#include <mutex>

namespace mw::local {
FileIo::FileIo(int descriptor, bool output) : fd(descriptor), size(fileStatus(fd).st_size)
{
    // This private FFmpeg build is used only by this module. Never send arbitrary
    // container metadata or decoder diagnostics to application logs.
    static std::once_flag initialized;
    std::call_once(initialized, [] { av_log_set_level(AV_LOG_QUIET); });
    constexpr int capacity = 64 * 1024;
    auto* buffer = static_cast<uint8_t*>(av_malloc(capacity));
    require(buffer, "无法分配音频缓存");
    io = avio_alloc_context(buffer, capacity, output, this,
        output ? nullptr : read, output ? write : nullptr, seek);
    if (!io) av_free(buffer);
    require(io, "无法打开音频缓冲区");
    io->seekable = AVIO_SEEKABLE_NORMAL;
}

FileIo::~FileIo()
{
    av_freep(&io->buffer);
    avio_context_free(&io);
}

int FileIo::read(void* opaque, uint8_t* data, int bytes)
{
    auto& file = *static_cast<FileIo*>(opaque);
    if (bytes <= 0 || file.position >= file.size) return AVERROR_EOF;
    const size_t size = std::min<int64_t>(bytes, file.size - file.position);
    ssize_t got;
    do {
        got = pread(file.fd, data, size, file.position);
    } while (got < 0 && errno == EINTR);
    if (got <= 0) return AVERROR(EIO);
    file.position += got;
    return static_cast<int>(got);
}

int FileIo::write(void* opaque, const uint8_t* data, int bytes)
{
    auto& file = *static_cast<FileIo*>(opaque);
    try {
        if (bytes < 0 || file.position > INT64_MAX - bytes) return AVERROR(EINVAL);
        writeAt(file.fd, data, bytes, file.position);
        file.position += bytes;
        file.size = std::max(file.size, file.position);
        return bytes;
    } catch (...) {
        return AVERROR(EIO);
    }
}

int64_t FileIo::seek(void* opaque, int64_t offset, int origin)
{
    auto& file = *static_cast<FileIo*>(opaque);
    origin &= ~AVSEEK_FORCE;
    if (origin == AVSEEK_SIZE) return file.size;
    if (origin != SEEK_SET && origin != SEEK_CUR && origin != SEEK_END) return AVERROR(EINVAL);
    const int64_t base = origin == SEEK_SET ? 0 : (origin == SEEK_CUR ? file.position : file.size);
    if (offset < -base || offset > INT64_MAX - base) return AVERROR(EINVAL);
    file.position = base + offset;
    return file.position;
}

void FileIo::attach(AVFormatContext* context) const
{
    context->pb = io;
    context->flags |= AVFMT_FLAG_CUSTOM_IO;
    context->io_open = [](AVFormatContext*, AVIOContext**, const char*, int, AVDictionary**) {
        return AVERROR(EPERM);
    };
}

Demuxer FileIo::open(const char* name) const
{
    const auto* format = av_find_input_format(name);
    require(format, "未包含此容器的解析器");
    AVFormatContext* context = avformat_alloc_context();
    require(context, "无法创建容器读取器");
    attach(context);
    context->max_streams = 16;
    context->error_recognition = AV_EF_EXPLODE;
    const int result = avformat_open_input(&context, nullptr, format, nullptr);
    Demuxer input(context);
    require(result >= 0 && input, "音频容器损坏或格式不受支持");
    return input;
}
namespace {
class PacketStream {
public:
    PacketStream(int fd, const char* format, AVCodecID expected)
        : io(fd, false), input(io.open(format)), packet(av_packet_alloc())
    {
        require(input && packet && avformat_find_stream_info(input.get(), nullptr) >= 0,
            "无法读取原始音频包");
        for (uint32_t i = 0; i < input->nb_streams; ++i) {
            auto* stream = input->streams[i];
            if (stream->disposition & AV_DISPOSITION_ATTACHED_PIC) continue;
            require(!audio && stream->codecpar->codec_type == AVMEDIA_TYPE_AUDIO &&
                stream->codecpar->codec_id == expected, "只支持单音轨的本地音频副本");
            audio = stream;
        }
        require(audio, "缺少可核对的音频包");
    }

    bool next()
    {
        for (;;) {
            av_packet_unref(packet.get());
            const int result = av_read_frame(input.get(), packet.get());
            if (result == AVERROR_EOF) {
                require(input->pb->error >= 0, "读取副本数据失败");
                return false;
            }
            require(result >= 0, "无法读取完整音频包");
            if (packet->stream_index != audio->index) continue;
            require(packet->size > 0 && !(packet->flags & AV_PKT_FLAG_CORRUPT) &&
                !av_packet_get_side_data(packet.get(), AV_PKT_DATA_ENCRYPTION_INFO, nullptr),
                "仅支持未加密的完整音频流");
            return true;
        }
    }

    FileIo io;
    Demuxer input;
    Packet packet;
    AVStream* audio = nullptr;
};
} // namespace
} // namespace mw::local

namespace mw {
void verifyPacketCopy(int source, int output, const std::string& format, Control& control)
{
    const AVCodecID expected = format == "MP3" ? AV_CODEC_ID_MP3 :
        (format == "ALAC" ? AV_CODEC_ID_ALAC : AV_CODEC_ID_AAC);
    const char* container = format == "MP3" ? "mp3" : "mov";
    local::PacketStream before(source, container, expected);
    local::PacketStream after(output, container, expected);
    auto* a = before.audio->codecpar;
    auto* b = after.audio->codecpar;
    require(a->sample_rate == b->sample_rate && a->ch_layout.nb_channels == b->ch_layout.nb_channels &&
        a->extradata_size == b->extradata_size && (a->extradata_size == 0 ||
        std::memcmp(a->extradata, b->extradata, a->extradata_size) == 0),
        "音频编码参数发生变化，已停止输出");
    const int64_t total = fileStatus(source).st_size;
    int64_t pos = 0;
    while (before.next()) {
        control.checkpoint(55 + static_cast<int>(std::min(29.0, 29.0 * pos / total)));
        const auto& x = before.packet;
        const auto& y = after.packet;
        require(after.next() && x->size == y->size && x->pts == y->pts && x->duration == y->duration &&
            av_cmp_q(before.audio->time_base, after.audio->time_base) == 0 &&
            std::memcmp(x->data, y->data, x->size) == 0, "音频包或时间戳发生变化，已停止输出");
        pos += x->size;
    }
    require(pos > 0 && !after.next(), "音频包数量不一致，已停止输出");
}
} // namespace mw
