#pragma once

#include "core.h"
#include <stdexcept>
#include <sys/stat.h>
#include <unistd.h>

namespace mw {
struct StorageError : std::runtime_error {
    using std::runtime_error::runtime_error;
};
struct IncompleteCopy : StorageError {
    using StorageError::StorageError;
};
inline void storageCheck(bool condition, const char* message)
{
    if (!condition) throw StorageError(message);
}
inline void require(bool condition, const char* message)
{
    if (!condition) throw std::runtime_error(message);
}

class OwnedFd {
public:
    explicit OwnedFd(int value) : fd(value) {}
    ~OwnedFd() { if (fd >= 0) close(fd); }
    OwnedFd(const OwnedFd&) = delete;
    OwnedFd& operator=(const OwnedFd&) = delete;
    int get() const { return fd; }
    int release() { int result = fd; fd = -1; return result; }
    void reset() { if (fd >= 0) close(release()); }
private:
    int fd;
};

struct stat fileStatus(int fd);
void requireScratchSpace(int fd, uint64_t bytes);
void readAt(int fd, void* target, size_t count, int64_t offset, bool output = false);
void writeAt(int fd, const void* source, size_t count, int64_t offset, bool output = false);
void encodeFlac(int source, int output, int compression, Control& control, int start);
int availableEncoders();
struct PcmSource {
    int fd;
    uint32_t rate;
    uint32_t channels;
    uint32_t bits;
    int64_t offset;
    int64_t bytes;
};
PcmSource pcmSource(int fd);
void completeWave(const PcmSource& pcm);
void decodeFlac(int source, int output, int last, Control& control);
void convertPcm(const PcmSource& input, int fd, uint32_t rate, uint32_t bits, Control& control);
void encodeAlac(const PcmSource& source, int output, Control& control);
void decodeAlac(int input, int wave, bool compare, int first, int last, Control& control);
void finishMp3(int fd, uint32_t rate, uint32_t channels, int64_t samples, Control& control);
void encodeSystem(const PcmSource& input, int output, bool aac, int kbps, Control& control);
void extractWave(int source, int output, bool flac, int firstTick, int endTick, Control& control);
enum class TagMode { Transcode, FillEmpty, Edit, Cue };
void copyTags(int source, int output, const Edits& edits, TagMode mode, int picture = -1);
void verifyPcm(int wave, int flac, Control& control);
void verifyPacketCopy(int source, int output, const std::string& format, Control& control);
void verifyAudioCopy(int source, int output, bool flac, Control& control);
} // namespace mw
