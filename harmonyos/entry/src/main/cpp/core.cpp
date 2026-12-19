#include "local_media.h"
#include <cstring>
#include <FLAC/format.h>
#include <taglib.h>
extern "C" {
#include <libavutil/avutil.h>
}
#include <algorithm>
#include <cerrno>
#include <fcntl.h>
#include <sys/statvfs.h>
#include <chrono>
#include <functional>
#include <cstdio>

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

static bool fits(int fd, uint64_t bytes)
{
    struct statvfs space{};
    // Some providers cannot report capacity. Always check actual writes too.
    if (!bytes || fstatvfs(fd, &space) != 0 || !space.f_frsize || !space.f_blocks) return true;
    return space.f_bavail >= 1 + (bytes - 1) / space.f_frsize;
}

void requireScratchSpace(int fd, uint64_t bytes)
{
    require(fits(fd, bytes), "应用暂存空间不足，请释放内置存储后重试");
}

void readAt(int fd, void* target, size_t count, int64_t offset, bool output)
{
    auto bytes = static_cast<uint8_t*>(target);
    while (count > 0) {
        const ssize_t n = pread(fd, bytes, count, offset);
        if (n < 0 && errno == EINTR) continue;
        if (output) storageCheck(n > 0, "输出读取中断，请检查设备和访问权限");
        if (n < 0 && (errno == EIO || errno == ENODEV || errno == EACCES))
            throw std::runtime_error("读取中断，请检查音乐库和访问权限");
        require(n > 0, "读取中断或文件已截断");
        count -= n;
        bytes += n;
        offset += n;
    }
}

void writeAt(int fd, const void* source, size_t count, int64_t offset, bool output)
{
    auto bytes = static_cast<const uint8_t*>(source);
    while (count > 0) {
        const ssize_t n = pwrite(fd, bytes, count, offset);
        if (n < 0 && errno == EINTR) continue;
        if (output) storageCheck(n > 0, "输出写入中断，请检查剩余空间和访问权限");
        require(n > 0, "暂存写入中断，请检查内置存储空间");
        count -= n;
        bytes += n;
        offset += n;
    }
}

namespace {
void copyFile(int from, int to, Control& control, int start, int end, bool output = false)
{
    const int64_t size = fileStatus(from).st_size;
    require(size > 0, "文件为空");
    if (!output) requireScratchSpace(to, size);
    std::vector<uint8_t> buffer(256 * 1024);
    for (int64_t offset = 0; offset < size;) {
        control.checkpoint(start + static_cast<int>(double(offset) / size * (end - start)));
        const size_t bytes = std::min<int64_t>(size - offset, buffer.size());
        readAt(from, buffer.data(), bytes, offset);
        writeAt(to, buffer.data(), bytes, offset, output);
        offset += bytes;
    }
    const bool complete = fileStatus(to).st_size == size;
    if (output) storageCheck(complete, "输出文件大小校验失败");
    require(complete, "暂存文件大小校验失败");
}

int scratch(int directory)
{
    static std::atomic<uint64_t> next{0};
    for (int attempt = 0; attempt < 64; ++attempt) {
        const auto name = ".mwb-" + std::to_string(getpid()) + "-" + std::to_string(next++);
        OwnedFd file(openat(directory, name.c_str(), O_RDWR | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600));
        if (file.get() < 0 && errno == EEXIST) continue;
        require(file.get() >= 0, "暂存空间不可用，请检查内置存储");
        // A private, unnamed staging file also disappears if the process is terminated.
        require(unlinkat(directory, name.c_str(), 0) == 0, "无法保护暂存文件");
        return file.release();
    }
    throw std::runtime_error("无法创建独立暂存文件");
}

void ensureUnchanged(const Request& req)
{
    if (!req.libraryPath.empty() || !req.libraryKey.empty()) {
        struct stat parent{};
        require(req.libraryPath.find('\0') == std::string::npos &&
            lstat(req.libraryPath.c_str(), &parent) == 0 && S_ISDIR(parent.st_mode) &&
            req.libraryKey == std::to_string(parent.st_dev) + "/" + std::to_string(parent.st_ino),
            "音乐库已断开或发生变化，请重新连接");
    }
    require(stamp(req.source) == req.stamp, "源文件已变化，请重新导入");
    if (!req.sourcePath.empty()) {
        struct stat current{};
        const auto opened = fileStatus(req.source);
        require(req.sourcePath.find('\0') == std::string::npos &&
            lstat(req.sourcePath.c_str(), &current) == 0 && S_ISREG(current.st_mode) &&
            opened.st_dev == current.st_dev && opened.st_ino == current.st_ino,
            "原位置的曲目已被移走或替换，请重新扫描");
    }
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
        if (unlinkat(dir, name.c_str(), 0) != 0 && errno != ENOENT) {
            throw IncompleteCopy("副本可能未完成，无法自动清理，请检查输出目录中的 " + name);
        }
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
        throw StorageError("无法创建归档目录，请检查授权");
    }
    OwnedFd folder(openat(parent, name.c_str(), O_DIRECTORY | O_NOFOLLOW | O_RDONLY | O_CLOEXEC));
    storageCheck(folder.get() >= 0, "归档目录不可用，不能使用符号链接");
    return folder.release();
}

bool sameFolder(int parent, const std::string& name, int opened)
{
    struct stat now{};
    const auto expected = fileStatus(opened);
    return fstatat(parent, name.c_str(), &now, AT_SYMLINK_NOFOLLOW) == 0 && S_ISDIR(now.st_mode) &&
        now.st_dev == expected.st_dev && now.st_ino == expected.st_ino;
}

void checkDestination(const Request& req)
{
    // A valid directory handle may outlive the mount or the original path.
    // Resolve solely for comparison. All writes use the already open descriptor.
    struct stat opened{}, named{};
    storageCheck(!req.destinationPath.empty() && req.destinationPath.find('\0') == std::string::npos &&
        fstat(req.destinationDir, &opened) == 0 && S_ISDIR(opened.st_mode) &&
        lstat(req.destinationPath.c_str(), &named) == 0 && S_ISDIR(named.st_mode) &&
        opened.st_dev == named.st_dev && opened.st_ino == named.st_ino,
        "输出目录已变化，请重新选择");
}

std::string temporaryName()
{
    static std::atomic<uint64_t> counter{0};
    return ".mwb-" + std::to_string(getpid()) + "-" +
        std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()) +
        "-" + std::to_string(counter++) + ".partial";
}

int moveExclusive(int dir, const std::string& source, const std::string& destination)
{
#ifdef __APPLE__
    return renameatx_np(dir, source.c_str(), dir, destination.c_str(), RENAME_EXCL);
#else
    return renameat2(dir, source.c_str(), dir, destination.c_str(), RENAME_NOREPLACE);
#endif
}

// The 2in1 document provider rejected RENAME_NOREPLACE on both tested
// images. API 20 also refused to remove a test file even after close. Do not
// create probes in a user directory. Finish and verify the private file first,
// then use one O_EXCL create. Never emulate no-replace with a plain rename.
#if defined(__OHOS__)
constexpr bool exclusiveMove = false;
#else
constexpr bool exclusiveMove = true;
#endif

// Do not pair a new track with someone else's lyrics or metadata. The
// Windows publisher also treats these adjacent files as name collisions.
bool sidecarExists(int dir, const std::string& stem, const std::string& suffix)
{
    for (const auto& extension : {".lrc", ".LRC", ".ttml", ".TTML", ".txt", ".TXT", ".amdl.json"}) {
        const auto name = stem + (std::strcmp(extension, ".amdl.json") == 0 ? suffix : "") + extension;
        struct stat st{};
        if (fstatat(dir, name.c_str(), &st, AT_SYMLINK_NOFOLLOW) == 0) return true;
        storageCheck(errno == ENOENT, "无法核对同名歌词或下载记录");
    }
    return false;
}

std::string copyAndCommit(const Request& req, int dir, int source, const std::string& suffix, Control& control,
                          const std::function<void()>& check, bool archive)
{
    const int64_t size = fileStatus(source).st_size;
    require(size > 0, "处理结果为空");
    checkDestination(req);
    storageCheck(fits(dir, size), "输出空间不足，请更换目录");
    const bool atomic = exclusiveMove && !req.directCreate;
    const int limit = archive ? 1 : 1000;
    for (int i = 0; i < limit; ++i) {
        const auto base = req.stem + (i == 0 ? "" : " (" + std::to_string(i + 1) + ")");
        const auto name = base + suffix;
        checkDestination(req);
        check();
        if (req.delivery && sidecarExists(dir, base, suffix)) continue;
        if (atomic) {
            struct stat existing{};
            if (fstatat(dir, name.c_str(), &existing, AT_SYMLINK_NOFOLLOW) == 0) continue;
            storageCheck(errno == ENOENT, "无法检查同名文件，请确认输出权限");
        }
        auto created = atomic ? temporaryName() : name;
        OwnedFd out(openat(dir, created.c_str(), O_CREAT | O_EXCL | O_RDWR | O_CLOEXEC | O_NOFOLLOW, 0600));
        if (out.get() < 0 && errno == EEXIST) continue;
        storageCheck(out.get() >= 0, "无法创建副本，请检查设备和输出权限");
        try {
            copyFile(source, out.get(), control, archive ? 1 : 85, archive ? 64 : 93, true);
            struct stat status{};
            storageCheck(fsync(out.get()) == 0 && fstat(out.get(), &status) == 0 && status.st_size == size,
                "输出同步或长度校验失败，请检查剩余空间和设备");
            // Read back the actual destination, including providers with direct exclusive creation.
            std::vector<uint8_t> before(256 * 1024), after(before.size());
            for (int64_t pos = 0; pos < size;) {
                const int start = archive ? 65 : 94;
                control.checkpoint(start + static_cast<int>((98 - start) * pos / size));
                const auto bytes = std::min<int64_t>(size - pos, before.size());
                readAt(source, before.data(), bytes, pos);
                readAt(out.get(), after.data(), bytes, pos, true);
                storageCheck(std::equal(before.begin(), before.begin() + bytes, after.begin()), "副本校验失败");
                pos += bytes;
            }
            control.checkpoint(99);
            check();
            checkDestination(req);
            storageCheck(stillOwned(dir, created, out.get()), "临时文件已移走或被替换");
            if (atomic) {
                if (moveExclusive(dir, created, name) != 0) {
                    if (errno != EEXIST) throw StorageError("无法安全提交成品，请检查存储设备");
                    rollbackOwned(dir, created, out.get());
                    continue;
                }
                created = name;
            }
            checkDestination(req);
            check();
            storageCheck(stillOwned(dir, created, out.get()), "输出文件已移走或被替换，请检查目录");
            if (req.delivery) storageCheck(!sidecarExists(dir, base, suffix), "保存期间出现了同名歌词或下载记录");
            control.committed();
            return name;
        } catch (...) {
            rollbackOwned(dir, created, out.get());
            throw;
        }
    }
    throw std::runtime_error(archive ? "归档目标已存在，原件保留" : "同名文件过多，请更换输出目录");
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
    const int base = req.destinationDir;
    checkDestination(req);
    OwnedFd artist(archiveFolder(base, req.folders[0]));
    OwnedFd album(archiveFolder(artist.get(), req.folders[1]));
    const int dir = album.get();
    auto check = [&] {
        storageCheck(sameFolder(base, req.folders[0], artist.get()) &&
            sameFolder(artist.get(), req.folders[1], dir), "归档目录已变化，请重新预览");
        noSidecar(dir, req.stem);
        ensureUnchanged(req);
    };
    return req.folders[0] + "/" + req.folders[1] + "/" + copyAndCommit(req, dir, req.source, suffix, control, check, true);
}

std::string publish(const Request& req, int staged, const std::string& extension, Control& control)
{
    validateName(req.stem);
    if (!req.delivery || (req.folders[0].empty() && req.folders[1].empty())) {
        return copyAndCommit(req, req.destinationDir, staged, extension, control, [&] { ensureUnchanged(req); }, false);
    }
    // Use one component for flat_album and two for artist_album. Neither
    // arbitrary service paths nor untrusted slash-containing names reach mkdirat.
    const auto& first = req.folders[0];
    const auto& second = req.folders[1];
    validateName(first);
    if (!second.empty()) validateName(second);
    const auto root = req.destinationDir;
    checkDestination(req);
    OwnedFd parent(archiveFolder(root, first));
    storageCheck(sameFolder(root, first, parent.get()), "艺人目录已变化");
    OwnedFd album(second.empty() ? -1 : archiveFolder(parent.get(), second));
    const int target = second.empty() ? parent.get() : album.get();
    auto check = [&] {
        storageCheck(sameFolder(root, first, parent.get()) &&
            (second.empty() || sameFolder(parent.get(), second, target)), "下载目录已变化，请重新选择");
        ensureUnchanged(req);
    };
    const auto relative = first + "/" + (second.empty() ? "" : second + "/");
    return relative + copyAndCommit(req, target, staged, extension, control, check, false);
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
    if (change) {
        convertPcm(pcm, adjusted.get(), rate, bits, control);
        decoded.reset(); // Release the old PCM before encoding the transformed track.
    }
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
    const bool fill = std::any_of(req.edits.begin(), req.edits.end(), [](const auto& value) { return !value.empty(); });
    copyTags(req.source, out, req.edits, fill ? TagMode::FillEmpty : TagMode::Transcode);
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
    if (aac) local::verifyAac(out, rate, input.channels,
        pcmSource(reference).bytes / (2 * input.channels), control);
    const Info after = inspect(out);
    require(after.format == (aac ? "AAC" : "MP3") && after.channels == input.channels &&
        after.sampleRate == rate && std::abs(after.durationMs - input.durationMs) <= 150,
        "系统编码后的格式、声道、采样率或时长校验失败");
    return aac ? ".m4a" : ".mp3";
}
} // namespace

namespace {
int readChild(int parent, const std::string& relative, size_t start, int depth)
{
    require(depth <= 32, "曲目目录层级过深");
    const auto slash = relative.find('/', start);
    const bool last = slash == std::string::npos;
    const auto name = relative.substr(start, last ? std::string::npos : slash - start);
    require(!name.empty() && name.front() != '.' && name.size() <= 255 &&
        name.find('\0') == std::string::npos && name.find('\\') == std::string::npos &&
        name != "tag-backups", "曲目相对位置无效");
    const int flags = O_NOFOLLOW | O_CLOEXEC | O_RDONLY | (last ? O_NONBLOCK : O_DIRECTORY);
    OwnedFd next(openat(parent, name.c_str(), flags));
    require(next.get() >= 0, "无法打开已有曲目");
    if (last) {
        require(S_ISREG(fileStatus(next.get()).st_mode) && stillOwned(parent, name, next.get()),
                "已有曲目已变化");
        return next.release();
    }
    OwnedFd result(readChild(next.get(), relative, slash + 1, depth + 1));
    require(sameFolder(parent, name, next.get()), "曲目所在目录已变化");
    return result.release();
}
} // namespace

int downloadChild(int directory, const std::string& path, const std::string& relative)
{
    Request dest{};
    dest.destinationDir = directory;
    dest.destinationPath = path;
    checkDestination(dest);
    require(relative.size() <= 4096, "曲目路径过长");
    OwnedFd file(readChild(directory, relative, 0, 0));
    checkDestination(dest);
    return file.release();
}

int downloadStage(int directory, const std::string& path, const std::string& id,
                  int fd, int64_t bytes, const std::string& action)
{
    require(id.size() == 32 && id.find_first_not_of("0123456789abcdef") == std::string::npos &&
        !path.empty() && path.front() == '/' && bytes >= 0 && bytes <= (int64_t{8} << 30), "暂存文件参数无效");
    Request dest{};
    dest.destinationDir = directory;
    dest.destinationPath = path;
    checkDestination(dest);
    // Some document providers permit creating a file but refuse to remove
    // even our own entry. On these systems the download buffer is an
    // anonymous private file. The selected output directory is still checked
    // before every operation and is the only place we publish a result.
    if (action == "scratch") {
        require(bytes >= 44 && S_ISDIR(fileStatus(fd).st_mode), "应用暂存目录不可用");
        requireScratchSpace(fd, uint64_t(bytes) + 1024 * 1024);
        storageCheck(fits(directory, uint64_t(bytes) + 1024 * 1024), "输出目录空间不足");
        return scratch(fd);
    }
    if (action == "p-check" || action == "p-rewind") {
        const auto status = fileStatus(fd);
        require(S_ISREG(status.st_mode) && status.st_nlink == 0 && status.st_size == bytes,
            "应用暂存文件已变化");
        if (action == "p-rewind") require(lseek(fd, 0, SEEK_SET) == 0, "无法回读暂存文件");
        return fd;
    }
    const auto name = "MWB-" + id + ".part";
    if (action == "open") {
        require(bytes >= 44 && fd == -1, "曲目长度无效");
        storageCheck(fits(directory, 2 * uint64_t(bytes) + 1024 * 1024), "空间不足，请为下载和成品预留空间");
        OwnedFd out(openat(directory, name.c_str(), O_CREAT | O_EXCL | O_RDWR | O_CLOEXEC | O_NOFOLLOW, 0600));
        storageCheck(out.get() >= 0, "无法在所选目录新建下载文件");
        return out.release();
    }
    storageCheck(stillOwned(directory, name, fd), "下载文件已被移走或替换");
    const auto status = fileStatus(fd);
    storageCheck(status.st_nlink == 1 && status.st_size == bytes, "下载文件长度或链接发生变化");
    if (action == "rewind") {
        storageCheck(lseek(fd, 0, SEEK_SET) == 0, "无法回读下载文件");
    } else if (action == "discard") {
        rollbackOwned(directory, name, fd);
    } else {
        require(action == "check", "未知的文件操作");
    }
    return fd;
}

int previewAlac(int source, int directory, const std::string& identity, Control& control)
{
    control.checkpoint(0);
    require(S_ISDIR(fileStatus(directory).st_mode) && stamp(source) == identity,
        "请重新确认 ALAC 原文件");
    OwnedFd wave(scratch(directory));
    decodeAlac(source, wave.get(), false, 1, 99, control);
    require(stamp(source) == identity && fileStatus(wave.get()).st_size > 44,
        "解码时原文件已发生变化");
    control.checkpoint(100);
    return wave.release();
}

std::string process(const Request& req, Control& control)
{
    control.checkpoint(0);
    ensureUnchanged(req);
    checkDestination(req);
    require(S_ISDIR(fileStatus(req.scratchDir).st_mode), "暂存目录不可用");
    const Info input = inspect(req.source);
    if (req.mode == "archive") return archiveCopy(req, input, control);
    if (req.mode == "receive") {
        require(input.durationMs > 0 && input.channels > 0 && input.sampleRate > 0, "无法识别下载的音频");
        const auto& fmt = input.format;
        require(fmt == "WAV" || fmt == "FLAC" || fmt == "ALAC" || fmt == "AAC" || fmt == "MP3",
            "不支持此下载格式");
        const auto suffix = fmt == "FLAC" ? ".flac" : (fmt == "WAV" ? ".wav" : (fmt == "MP3" ? ".mp3" : ".m4a"));
        return publish(req, req.source, suffix, control);
    }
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
