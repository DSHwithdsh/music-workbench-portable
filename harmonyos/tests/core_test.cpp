#include "core.h"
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
    auto info = mw::inspect(source);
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
