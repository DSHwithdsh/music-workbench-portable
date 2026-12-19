#pragma once

#include "core.h"
#include <stdexcept>
#include <sys/stat.h>
#include <unistd.h>

namespace mw {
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
private:
    int fd;
};

struct stat fileStatus(int fd);
void readAt(int fd, void* target, size_t count, int64_t offset);
void writeAt(int fd, const void* source, size_t count, int64_t offset);
void transcode(int source, int output, bool toFlac, int compression, Control& control, int start = 1);
void extractWave(int source, int output, bool flac, int firstTick, int endTick, Control& control);
enum class TagMode { Transcode, Edit, Cue };
void copyTags(int source, int output, const Edits& edits, TagMode mode);
void verifyPcm(int wave, int flac, Control& control);
void verifyAudioCopy(int source, int output, bool flac, Control& control);
} // namespace mw
