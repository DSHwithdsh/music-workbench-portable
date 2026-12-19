#pragma once

#include <array>
#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <mutex>
#include <string>
#include <vector>

namespace mw {
constexpr size_t FieldCount = 9;
// The order is part of the local Node-API contract. Empty edit means keep, never clear.
constexpr std::array<const char*, FieldCount> Fields = {
    "TITLE", "ARTIST", "ALBUM", "ALBUMARTIST", "TRACKNUMBER",
    "DISCNUMBER", "DATE", "GENRE", "LYRICS"
};
using Edits = std::array<std::string, FieldCount>;

struct Info {
    std::string stamp;
    std::string format;
    std::string adamId;
    int sampleRate = 0;
    int bits = 0;
    int channels = 0;
    int bitrate = 0;
    int64_t durationMs = 0;
    int64_t size = 0;
    int covers = 0;
    std::array<std::vector<std::string>, FieldCount> fields;
};

class Control {
public:
    void checkpoint(int percent);
    void cancel();
    void pause(bool enabled);
    void committed() { progress.store(100); }
    int percent() const { return progress.load(); }
private:
    std::mutex mutex;
    std::condition_variable changed;
    std::atomic<int> progress{0};
    bool paused = false;
    bool cancelled = false;
};

struct Request {
    int source;
    int scratchDir;
    int destinationDir;
    std::string stamp;
    std::string mode; // preset ID, cue-flac, cue-wav, tags or lrc
    std::string stem;
    int compression = 5;
    Edits edits{};
    int firstTick = -1; // CUE time base is 75 ticks per second.
    int endTick = -1;   // exclusive, -1 denotes the end of the original stream
    int picture = -1;   // optional local cover, never a remote URI
    std::string pictureStamp{};
    std::array<std::string, 2> folders{};
    int sampleRate = 0; // 0 = preserve the input
    int bitDepth = 0;
    std::string libraryPath{};
    std::string libraryKey{};
    std::string sourcePath{}; // only for a scanned, authorized directory
    std::string destinationPath{}; // check path identity, never use it for file creation
    bool delivery = false; // download folder policy and sidecar collision protection
    bool directCreate = false; // exercise the PC publication path in host tests too
};

// Open an existing result under the same output root, never following links.
int downloadChild(int directory, const std::string& path, const std::string& relative);
// API 20-25 use anonymous app buffers. Check the chosen root for both storage paths.
// The open operation returns a caller-owned FD. Other operations check its identity.
int downloadStage(int directory, const std::string& path, const std::string& id,
                  int fd, int64_t bytes, const std::string& action);
std::string versions();
std::string stamp(int fd);
Info inspect(int fd);
std::vector<uint8_t> cover(int fd);
// The caller owns the anonymous WAV descriptor returned by this function.
int previewAlac(int source, int directory, const std::string& identity, Control& control);
std::string process(const Request& request, Control& control);
} // namespace mw
