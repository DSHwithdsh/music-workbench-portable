#include "internal.h"
#include "local_media.h"
#include <cstdio>
#include <cstdlib>
#include <memory>
#include <chrono>
#include <fcntl.h>
#include <future>
#include <iostream>
#include <stdexcept>
#include <unistd.h>

// Host-only driver. Uses the same file descriptors and worker as the HAP.
int run(int argc, char** argv)
{
    if (argc == 1) {
        std::cout << mw::versions() << "\n";
        return 0;
    }
    if (argc < 3) return 2;
    const std::string operation = argv[1];
    const int source = open(argv[2], O_RDONLY | O_NOFOLLOW);
    if (source < 0) throw std::runtime_error("cannot open source");
    if (operation == "read-child" && argc == 4) {
        mw::OwnedFd dir(source);
        mw::OwnedFd file(mw::downloadChild(dir.get(), argv[2], argv[3]));
        std::cout << mw::fileStatus(file.get()).st_size << "\n";
        return 0;
    }
    if (operation == "test-part" && argc == 5) {
        const std::string root = argv[2], id = argv[3], action = argv[4];
        const std::string path = root + "/MWB-" + id + ".part";
        mw::OwnedFd dir(source);
        const int64_t size = action == "large" ? (int64_t{8} << 30) + 1 : 44;
        const bool anonymous = action.rfind("private", 0) == 0;
        mw::OwnedFd file(mw::downloadStage(source, root, id, anonymous ? source : -1,
            size, anonymous ? "scratch" : "open"));
        const std::string content(44, 't');
        mw::require(write(file.get(), content.data(), content.size()) == 44, "test write failed");
        if (anonymous) {
            mw::require(mw::fileStatus(file.get()).st_nlink == 0, "private scratch must be unlinked");
        }
        if (action == "swapped") {
            mw::require(rename(path.c_str(), (root + "/saved").c_str()) == 0, "test rename failed");
            mw::OwnedFd other(open(path.c_str(), O_CREAT | O_EXCL | O_WRONLY, 0600));
            mw::require(write(other.get(), content.data(), content.size()) == 44, "test replace failed");
        } else if (action == "hardlink") {
            mw::require(link(path.c_str(), (root + "/link").c_str()) == 0, "test link failed");
        } else if (action == "volume" || action == "private-volume") {
            mw::require(rename(root.c_str(), (root + "-old").c_str()) == 0, "test move failed");
            mw::require(mkdir(root.c_str(), 0700) == 0, "test mkdir failed");
        } else if (action == "collision") {
            mw::OwnedFd duplicate(mw::downloadStage(source, root, id, -1, size, "open"));
            return 0;
        }
        mw::downloadStage(source, root, id, file.get(),
            action == "wrong-size" || action == "private-size" ? 45 : 44,
            anonymous || action == "named-private" ? "p-check" : "check");
        mw::downloadStage(source, root, id, file.get(), 44, anonymous ? "p-rewind" : "rewind");
        std::string readback(44, ' ');
        mw::require(read(file.get(), readback.data(), 44) == 44 && content == readback, "test rewind failed");
        if (!anonymous) mw::downloadStage(source, root, id, file.get(), 44, "discard");
        return 0;
    }
    if (operation == "check-space" && argc == 4) {
        mw::requireScratchSpace(source, std::stoull(argv[3]));
        close(source);
        return 0;
    }
    if ((operation == "aac-m4a" || operation == "check-aac") && argc == 6) {
        const int rate = std::stoi(argv[3]), channels = std::stoi(argv[4]);
        const int64_t samples = std::stoll(argv[5]);
        mw::Control control;
        if (operation == "check-aac") {
            mw::local::verifyAac(source, rate, channels, samples, control);
            close(source);
            return 0;
        }
        const int64_t bytes = mw::fileStatus(source).st_size;
        if (bytes < 1 || bytes > 8 * 1024 * 1024) throw std::runtime_error("invalid fixture size");
        std::vector<uint8_t> data(bytes);
        mw::readAt(source, data.data(), data.size(), 0);
        close(source);
        std::unique_ptr<FILE, decltype(&fclose)> file(tmpfile(), fclose);
        if (!file) throw std::runtime_error("cannot allocate scratch");
        const int target = fileno(file.get());
        {
            mw::local::AacWriter mux(target, rate, channels, samples);
            mux.write(data.data(), data.size());
            mux.finish();
        }
        mw::local::verifyAac(target, rate, channels, samples, control);
        data.resize(mw::fileStatus(target).st_size);
        mw::readAt(target, data.data(), data.size(), 0);
        std::cout.write(reinterpret_cast<const char*>(data.data()), data.size());
        return 0;
    }
    if (operation == "mp3-frames") {
        if (argc != 6) return 2;
        std::unique_ptr<FILE, decltype(&fclose)> temp(tmpfile(), fclose);
        if (!temp) throw std::runtime_error("cannot allocate scratch");
        const int target = fileno(temp.get());
        const int64_t bytes = mw::fileStatus(source).st_size;
        if (bytes < 1 || bytes > 1024 * 1024) throw std::runtime_error("invalid framing fixture");
        std::vector<uint8_t> data(bytes);
        mw::readAt(source, data.data(), data.size(), 0);
        close(source);
        mw::writeAt(target, data.data(), data.size(), 0);
        mw::Control progress;
        mw::finishMp3(target, std::stoul(argv[3]), std::stoul(argv[4]), std::stoll(argv[5]), progress);
        std::cout << mw::fileStatus(target).st_size << "\n";
        return 0;
    }
    auto info = mw::inspect(source);
    if (operation == "catalog-id") {
        std::cout << info.adamId << "\n";
        close(source);
        return 0;
    }
    if (operation == "inspect") {
        std::cout << info.format << " " << info.sampleRate << " " << info.bits << " " << info.channels
                  << " " << info.durationMs << " " << info.covers << " " << mw::cover(source).size() << "\n";
        for (size_t i = 0; i < mw::FieldCount; ++i) {
            for (const auto& value : info.fields[i]) std::cout << mw::Fields[i] << "=" << value << "\n";
        }
        close(source);
        return 0;
    }
    if (argc < 5) return 2;
    const int dir = open(argv[3], O_DIRECTORY | O_RDONLY);
    if (dir < 0) throw std::runtime_error("cannot open test directory");
    mw::Control control;
    mw::Request request{source, dir, dir, info.stamp, operation, argv[4]};
    if (operation == "preview" || operation == "preview-stale" || operation == "preview-cancel") {
        if (operation == "preview-cancel") control.cancel();
        mw::OwnedFd wave(mw::previewAlac(source, dir, info.stamp +
            (operation == "preview-stale" ? "!" : ""), control));
        const auto status = mw::fileStatus(wave.get());
        mw::require(status.st_nlink == 0 && status.st_size > 44 && status.st_size <= 16 * 1024 * 1024 &&
            control.percent() == 100, "preview should be private and complete");
        std::vector<uint8_t> bytes(status.st_size);
        mw::readAt(wave.get(), bytes.data(), bytes.size(), 0);
        std::cout.write(reinterpret_cast<const char*>(bytes.data()), bytes.size());
        close(source);
        close(dir);
        return 0;
    }
    request.directCreate = std::getenv("MWB_TEST_DIRECT") != nullptr;
    request.sourcePath = argv[2];
    request.destinationPath = argv[3];
    if (operation == "archive") {
        if (argc != 7) return 2;
        request.folders = {argv[5], argv[6]};
    }
    if (operation == "picture" || operation == "stale-picture") {
        if (argc != 6) return 2;
        request.mode = "tags";
        request.picture = open(argv[5], O_RDONLY | O_NOFOLLOW);
        request.pictureStamp = mw::stamp(request.picture);
        if (operation == "stale-picture") request.pictureStamp += "-stale";
    }
    if (operation == "tags" || operation == "lrc") {
        if (argc != 7) return 2;
        request.edits.at(std::stoul(argv[5])) = argv[6];
    }
    if (operation == "cue-flac" || operation == "cue-wav") {
        if (argc != 7) return 2;
        request.firstTick = std::stoi(argv[5]);
        request.endTick = std::stoi(argv[6]);
        request.edits[0] = argv[4];
        request.edits[4] = "1";
    }
    if (operation == "flac" && argc > 5) request.compression = std::stoi(argv[5]);
    if (operation == "download" && argc == 8) {
        request.delivery = true;
        request.mode = argv[5];
        request.folders = {argv[6], argv[7]};
    }
    if (operation == "deliver") {
        if (argc != 6) return 2;
        request.mode = argv[5];
        request.edits[0] = "来自服务";
        request.edits[1] = "合成组合";
        request.edits[2] = "下载测试";
        request.edits[4] = "1";
    }
    if (operation == "convert") {
        if (argc != 8) return 2;
        request.mode = argv[5];
        request.sampleRate = std::stoi(argv[6]);
        request.bitDepth = std::stoi(argv[7]);
    }
    if (operation == "changed") {
        request.stamp += "-stale";
        request.mode = "flac";
    }
    if (operation == "cancel" || operation == "resume") {
        request.mode = "flac";
        control.pause(true);
        auto task = std::async(std::launch::async, [&] { return mw::process(request, control); });
        if (task.wait_for(std::chrono::milliseconds(30)) != std::future_status::timeout)
            throw std::runtime_error("pause ignored");
        if (operation == "cancel") control.cancel();
        else control.pause(false);
        std::cout << task.get() << "\n";
    } else {
        std::cout << mw::process(request, control) << "\n";
    }
    close(source);
    close(dir);
    if (request.picture >= 0) close(request.picture);
    return control.percent() == 100 ? 0 : 1;
}

int main(int argc, char** argv)
{
    try {
        return run(argc, argv);
    } catch (const std::exception& error) {
        std::cerr << error.what() << "\n";
        return 1;
    }
}
