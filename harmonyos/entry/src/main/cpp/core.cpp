#include "internal.h"
#include <FLAC/format.h>
#include <taglib.h>
extern "C" {
#include <libavutil/avutil.h>
}
#include <algorithm>
#include <cerrno>
#include <fcntl.h>

namespace mw {
std::string versions()
{
    return std::string("libFLAC ") + FLAC__VERSION_STRING + "  ·  TagLib " +
        std::to_string(TAGLIB_MAJOR_VERSION) + "." + std::to_string(TAGLIB_MINOR_VERSION) +
        "." + std::to_string(TAGLIB_PATCH_VERSION) + "  ·  FFmpeg " + av_version_info();
}

void Control::checkpoint(int percent)
{
    std::unique_lock<std::mutex> lock(mutex);
    changed.wait(lock, [this] { return !paused || cancelled; });
    require(!cancelled, "任务已取消");
    progress.store(std::clamp(percent, 0, 100));
}

void Control::pause(bool enabled)
{
    std::lock_guard<std::mutex> lock(mutex);
    paused = enabled;
    changed.notify_all();
}

void Control::cancel()
{
    std::lock_guard<std::mutex> lock(mutex);
    cancelled = true;
    changed.notify_all();
}

struct stat fileStatus(int fd)
{
    struct stat status{};
    require(fstat(fd, &status) == 0, "无法检查文件，请重新授权");
    return status;
}

std::string stamp(int fd)
{
    const auto status = fileStatus(fd);
    require(S_ISREG(status.st_mode) && status.st_size > 0, "请选择非空的普通音乐文件");
#ifdef __APPLE__
    const auto modified = status.st_mtimespec;
#else
    const auto modified = status.st_mtim;
#endif
    return std::to_string(status.st_dev) + "/" + std::to_string(status.st_ino) + "/" +
        std::to_string(status.st_size) + "/" + std::to_string(modified.tv_sec) + "/" +
        std::to_string(modified.tv_nsec);
}

void readAt(int fd, void* target, size_t count, int64_t offset)
{
    auto bytes = static_cast<uint8_t*>(target);
    while (count > 0) {
        const ssize_t n = pread(fd, bytes, count, offset);
        if (n < 0 && errno == EINTR) continue;
        require(n > 0, "读取中断或文件已截断");
        count -= n;
        bytes += n;
        offset += n;
    }
}

void writeAt(int fd, const void* source, size_t count, int64_t offset)
{
    auto bytes = static_cast<const uint8_t*>(source);
    while (count > 0) {
        const ssize_t n = pwrite(fd, bytes, count, offset);
        if (n < 0 && errno == EINTR) continue;
        require(n > 0, "写入中断，请检查剩余空间和访问权限");
        count -= n;
        bytes += n;
        offset += n;
    }
}

namespace {
void copyFile(int from, int to, Control& control, int start, int end)
{
    const int64_t size = fileStatus(from).st_size;
    require(size > 0, "文件为空");
    std::vector<uint8_t> buffer(256 * 1024);
    for (int64_t offset = 0; offset < size;) {
        control.checkpoint(start + static_cast<int>(double(offset) / size * (end - start)));
        const size_t bytes = std::min<int64_t>(size - offset, buffer.size());
        readAt(from, buffer.data(), bytes, offset);
        writeAt(to, buffer.data(), bytes, offset);
        offset += bytes;
    }
    require(fileStatus(to).st_size == size, "输出文件大小校验失败");
}

int scratch(int directory)
{
    static std::atomic<uint64_t> next{0};
    for (int attempt = 0; attempt < 64; ++attempt) {
        const auto name = ".mwb-" + std::to_string(getpid()) + "-" + std::to_string(next++);
        OwnedFd file(openat(directory, name.c_str(), O_RDWR | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600));
        if (file.get() < 0 && errno == EEXIST) continue;
        require(file.get() >= 0, "暂存空间不可用");
        // A private, unnamed staging file also disappears if the process is terminated.
        require(unlinkat(directory, name.c_str(), 0) == 0, "无法保护暂存文件");
        return file.release();
    }
    throw std::runtime_error("无法创建独立暂存文件");
}

void ensureUnchanged(const Request& req)
{
    require(stamp(req.source) == req.stamp, "源文件已变化，请重新导入");
    if (req.picture >= 0) {
        require(req.mode == "tags" && stamp(req.picture) == req.pictureStamp,
                "封面文件已变化，请重新选择");
    }
}

bool stillOwned(int dir, const std::string& name, int fd)
{
    struct stat current{}, owned{};
    return fstat(fd, &owned) == 0 && fstatat(dir, name.c_str(), &current, AT_SYMLINK_NOFOLLOW) == 0 &&
        current.st_dev == owned.st_dev && current.st_ino == owned.st_ino && S_ISREG(current.st_mode);
}

void rollbackOwned(int dir, const std::string& name, int fd)
{
    if (stillOwned(dir, name, fd)) {
        require(unlinkat(dir, name.c_str(), 0) == 0, "未能移除未完成的副本，请检查输出目录");
    }
}

void validateName(const std::string& name)
{
    require(!name.empty() && name.size() <= 180 && name.front() != '.' &&
        name.find_first_of("/\\:*?\"<>|") == std::string::npos &&
        std::none_of(name.begin(), name.end(), [](unsigned char c) { return c < 32; }),
        "输出文件名无效");
}

int archiveFolder(int parent, const std::string& name)
{
    if (mkdirat(parent, name.c_str(), 0755) != 0 && errno != EEXIST) {
        throw std::runtime_error("无法创建归档目录，请检查授权");
    }
    OwnedFd folder(openat(parent, name.c_str(), O_DIRECTORY | O_NOFOLLOW | O_RDONLY | O_CLOEXEC));
    require(folder.get() >= 0, "归档目录不可用，不能使用符号链接");
    return folder.release();
}

bool sameFolder(int parent, const std::string& name, int opened)
{
    struct stat now{};
    const auto expected = fileStatus(opened);
    return fstatat(parent, name.c_str(), &now, AT_SYMLINK_NOFOLLOW) == 0 && S_ISDIR(now.st_mode) &&
        now.st_dev == expected.st_dev && now.st_ino == expected.st_ino;
}

void noSidecar(int dir, const std::string& stem)
{
    for (const char* suffix : {".lrc", ".ttml", ".LRC", ".TTML"}) {
        struct stat item{};
        require(fstatat(dir, (stem + suffix).c_str(), &item, AT_SYMLINK_NOFOLLOW) < 0 && errno == ENOENT,
            "目标已有同名歌词或无法确认，请先检查目录");
    }
}

std::string archiveCopy(const Request& req, const Info& input, Control& control)
{
    validateName(req.stem);
    for (const auto& name : req.folders) validateName(name);
    std::string suffix;
    if (input.format == "AAC" || input.format == "ALAC") suffix = ".m4a";
    else if (input.format == "MP3") suffix = ".mp3";
    else if (input.format == "FLAC") suffix = ".flac";
    else if (input.format == "WAV") suffix = ".wav";
    else if (input.format == "Opus") suffix = ".opus";
    else if (input.format == "WavPack") suffix = ".wv";
    else throw std::runtime_error("该音频格式暂不能归档");
    const auto name = req.stem + suffix;
    const int base = req.destinationDir;
    OwnedFd artist(archiveFolder(base, req.folders[0]));
    OwnedFd album(archiveFolder(artist.get(), req.folders[1]));
    const int dir = album.get();
    auto check = [&] {
        require(sameFolder(base, req.folders[0], artist.get()) &&
            sameFolder(artist.get(), req.folders[1], dir), "归档目录已变化，请重新预览");
        noSidecar(dir, req.stem);
        ensureUnchanged(req);
    };
    check();
    OwnedFd out(openat(dir, name.c_str(), O_CREAT | O_EXCL | O_RDWR | O_CLOEXEC | O_NOFOLLOW, 0600));
    require(out.get() >= 0, "归档目标已存在或不可写，原件保留");
    try {
        copyFile(req.source, out.get(), control, 1, 64);
        require(fsync(out.get()) == 0, "归档同步失败");
        std::vector<uint8_t> before(256 * 1024), after(before.size());
        for (int64_t pos = 0; pos < input.size;) {
            control.checkpoint(65 + static_cast<int>(34.0 * pos / input.size));
            const auto bytes = std::min<int64_t>(input.size - pos, before.size());
            readAt(req.source, before.data(), bytes, pos);
            readAt(out.get(), after.data(), bytes, pos);
            require(std::equal(before.begin(), before.begin() + bytes, after.begin()), "归档副本校验失败");
            pos += bytes;
        }
        check();
        require(stillOwned(dir, name, out.get()) && fileStatus(out.get()).st_size == input.size,
            "归档副本已被替换或移动");
        control.checkpoint(100);
        return req.folders[0] + "/" + req.folders[1] + "/" + name;
    } catch (...) {
        rollbackOwned(dir, name, out.get());
        throw;
    }
}

std::string publish(const Request& req, int staged, const std::string& extension, Control& control)
{
    validateName(req.stem);
    for (int i = 0; i < 1000; ++i) {
        const auto name = req.stem + (i == 0 ? "" : " (" + std::to_string(i + 1) + ")") + extension;
        const int dir = req.destinationDir;
        OwnedFd out(openat(dir, name.c_str(), O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC | O_NOFOLLOW, 0600));
        if (out.get() < 0 && errno == EEXIST) continue;
        require(out.get() >= 0, "输出目录不可写，请重新选择目录");
        try {
            copyFile(staged, out.get(), control, 85, 99);
            require(fsync(out.get()) == 0, "输出文件同步失败");
            ensureUnchanged(req);
            control.checkpoint(100);
            require(stillOwned(dir, name, out.get()), "输出文件已移走或被替换，请检查目录");
            return name;
        } catch (...) {
            rollbackOwned(dir, name, out.get());
            throw;
        }
    }
    throw std::runtime_error("同名文件过多，请更换输出目录");
}
// Decode once into a private PCM file when required. The normal FLAC/ALAC
// to WAV paths can write directly into the unpublished output. After a DSP
// change, lossless encoders are verified against the transformed PCM.
std::string convertAudio(const Request& req, const Info& input, int out, Control& control)
{
    const bool toWave = req.mode == "wav";
    const bool toFlac = req.mode == "flac";
    const bool toAlac = req.mode == "alac";
    const bool fromWave = input.format == "WAV";
    const bool fromFlac = input.format == "FLAC";
    const bool fromAlac = input.format == "ALAC";
    const bool lossless = toWave || toFlac || toAlac;
    require(fromWave || fromFlac || fromAlac, "请选择整数 PCM WAV、FLAC 或 ALAC");
    require(req.compression >= 0 && req.compression <= 8, "FLAC 压缩等级应为 0 到 8");
    require(req.sampleRate == 0 || req.sampleRate == 44100 || req.sampleRate == 48000, "目标采样率无效");
    require(req.bitDepth == 0 || req.bitDepth == 16 || req.bitDepth == 24, "目标位深无效");
    const int rate = req.sampleRate ? req.sampleRate : input.sampleRate;
    const int bits = req.bitDepth ? req.bitDepth : input.bits;
    const bool change = rate != input.sampleRate || bits != input.bits;
    require(change || !((toWave && fromWave) || (toFlac && fromFlac) || (toAlac && fromAlac)),
        "无损转码需更换格式或调整规格");
    if (toAlac) require(bits == 16 || bits == 24, "ALAC 暂支持 16 位和 24 位整数 PCM");
    if (!lossless) {
#ifdef MW_HARMONY_CODEC
        require(req.mode == "aac_128" || req.mode == "aac_256" || req.mode == "aac_320" || req.mode == "mp3_320",
            "不支持的目标格式");
        require(bits == 16 && (rate == 44100 || rate == 48000), "有损编码请先选择 16 位和 44.1 或 48 kHz");
#else
        throw std::runtime_error("不支持的目标格式");
#endif
    }
    const bool direct = toWave && !change;
    const int decodeEnd = direct ? 54 : (change ? 16 : 20);
    OwnedFd decoded(!fromWave && !direct ? scratch(req.scratchDir) : -1);
    const int source = fromWave ? req.source : (direct ? out : decoded.get());
    if (fromFlac) decodeFlac(req.source, source, decodeEnd, control);
    if (fromAlac) decodeAlac(req.source, source, false, 1, decodeEnd, control);
    const auto pcm = pcmSource(source);
    require(int(pcm.rate) == input.sampleRate && int(pcm.bits) == input.bits && int(pcm.channels) == input.channels,
        "解码规格与源文件头不符");
    OwnedFd adjusted(change ? scratch(req.scratchDir) : -1);
    if (change) convertPcm(pcm, adjusted.get(), rate, bits, control);
    const int reference = change ? adjusted.get() : source;
    if (toWave) {
        if (!direct) copyFile(reference, out, control, 35, 54);
    } else if (toFlac) {
        encodeFlac(reference, out, req.compression, control, std::max(1, control.percent()));
    } else if (toAlac) {
        encodeAlac(pcmSource(reference), out, control);
#ifdef MW_HARMONY_CODEC
    } else {
        const int kbps = req.mode == "aac_128" ? 128 : (req.mode == "aac_256" ? 256 : 320);
        encodeSystem(pcmSource(reference), out, req.mode != "mp3_320", kbps, control);
#endif
    }
    control.checkpoint(lossless ? (toAlac ? 68 : 55) : 81);
    copyTags(req.source, out, Edits{}, TagMode::Transcode);
    if (toFlac) {
        verifyPcm(reference, out, control);
        return ".flac";
    }
    if (toWave) {
        if (change) verifyAudioCopy(reference, out, false, control);
        else if (fromFlac) verifyPcm(out, req.source, control);
        else decodeAlac(req.source, out, true, 56, 84, control);
        return ".wav";
    }
    if (toAlac) {
        decodeAlac(out, reference, true, 69, 84, control);
        return ".m4a";
    }
    const bool aac = req.mode != "mp3_320";
    const Info after = inspect(out);
    require(after.format == (aac ? "AAC" : "MP3") && after.channels == input.channels &&
        after.sampleRate == rate && std::abs(after.durationMs - input.durationMs) <= 150,
        "系统编码后的格式、声道、采样率或时长校验失败");
    return aac ? ".m4a" : ".mp3";
}
} // namespace

std::string process(const Request& req, Control& control)
{
    control.checkpoint(0);
    ensureUnchanged(req);
    require(S_ISDIR(fileStatus(req.destinationDir).st_mode), "请选择输出目录");
    require(S_ISDIR(fileStatus(req.scratchDir).st_mode), "暂存目录不可用");
    const Info input = inspect(req.source);
    if (req.mode == "archive") return archiveCopy(req, input, control);
    OwnedFd stage(scratch(req.scratchDir));
    const int out = stage.get();
    std::string extension;
    if (req.mode == "lrc") {
        const auto& text = req.edits.back();
        require(!text.empty() && text.size() <= 1024 * 1024 && text.find('\0') == std::string::npos,
                "歌词为空、过长或包含无效字符");
        writeAt(out, text.data(), text.size(), 0);
        extension = ".lrc";
    } else if (req.mode == "tags") {
        const bool mp4 = input.format == "ALAC" || input.format == "AAC";
        require(mp4 || input.format == "MP3" || input.format == "WAV" || input.format == "FLAC",
            "当前格式不支持写入标签副本");
        require(req.picture >= 0 || std::any_of(req.edits.begin(), req.edits.end(),
            [](const std::string& value) { return !value.empty(); }), "请先填写要修改的标签");
        extension = mp4 ? ".m4a" : (input.format == "MP3" ? ".mp3" : (input.format == "FLAC" ? ".flac" : ".wav"));
        copyFile(req.source, out, control, 1, 50);
        copyTags(req.source, out, req.edits, TagMode::Edit, req.picture);
        if (mp4 || input.format == "MP3") verifyPacketCopy(req.source, out, input.format, control);
        else verifyAudioCopy(req.source, out, input.format == "FLAC", control);
    } else if (req.mode == "cue-flac" || req.mode == "cue-wav") {
        require(input.format == "WAV" || input.format == "FLAC", "整轨仅支持 WAV 或 FLAC");
        require(req.compression >= 0 && req.compression <= 8, "FLAC 压缩等级应为 0 到 8");
        const bool toFlac = req.mode == "cue-flac";
        extension = toFlac ? ".flac" : ".wav";
        OwnedFd clip(scratch(req.scratchDir));
        extractWave(req.source, clip.get(), input.format == "FLAC", req.firstTick, req.endTick, control);
        if (toFlac) encodeFlac(clip.get(), out, req.compression, control, 20);
        else copyFile(clip.get(), out, control, 20, 54);
        control.checkpoint(55);
        copyTags(req.source, out, req.edits, TagMode::Cue);
        if (toFlac) verifyPcm(clip.get(), out, control);
        else verifyAudioCopy(clip.get(), out, false, control);
    } else {
        extension = convertAudio(req, input, out, control);
    }
    control.checkpoint(85);
    ensureUnchanged(req);
    return publish(req, out, extension, control);
}
} // namespace mw
