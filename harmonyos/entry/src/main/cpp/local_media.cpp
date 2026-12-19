#include "local_media.h"
#include <algorithm>
#include <cerrno>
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
} // namespace mw::local
