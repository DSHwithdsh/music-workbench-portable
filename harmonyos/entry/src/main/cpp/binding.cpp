#include <napi/native_api.h>
#include "internal.h"
#include <cstring>
#include <cmath>
#include <map>
#include <memory>

namespace {
enum class Operation { Inspect, Cover, Convert, Capabilities, Preview };

struct Work {
    explicit Work(Operation op) : operation(op) {}
    ~Work()
    {
        if (source >= 0) close(source);
        if (preview >= 0) close(preview);
        if (cache >= 0) close(cache);
        if (directory >= 0) close(directory);
        if (request.picture >= 0) close(request.picture);
    }
    Operation operation;
    napi_async_work handle = nullptr;
    napi_deferred promise = nullptr;
    int source = -1, cache = -1, directory = -1;
    int preview = -1;
    int id = 0;
    int encoders = 0;
    mw::Request request{};
    mw::Info info{};
    std::vector<uint8_t> picture;
    std::string output;
    std::string error;
    bool storageFault = false;
    bool incompleteCopy = false;
    std::shared_ptr<mw::Control> control;
};

std::mutex registryMutex;
std::map<int, std::shared_ptr<mw::Control>> registry;

napi_value text(napi_env env, const std::string& value)
{
    napi_value result = nullptr;
    napi_create_string_utf8(env, value.data(), value.size(), &result);
    return result;
}

napi_value integer(napi_env env, int64_t value)
{
    napi_value result = nullptr;
    napi_create_int64(env, value, &result);
    return result;
}

std::string readText(napi_env env, napi_value value, size_t limit)
{
    size_t size = 0;
    mw::require(napi_get_value_string_utf8(env, value, nullptr, 0, &size) == napi_ok &&
                size <= limit, "文字过长或参数无效");
    std::string buffer(size + 1, '\0');
    mw::require(napi_get_value_string_utf8(env, value, buffer.data(), buffer.size(), &size) == napi_ok,
                "不能读取文本参数");
    buffer.resize(size);
    return buffer;
}

int readNumber(napi_env env, napi_value value)
{
    int32_t number = 0;
    mw::require(napi_get_value_int32(env, value, &number) == napi_ok, "参数应为数字");
    return number;
}

int descriptor(napi_env env, napi_value value)
{
    // Keep descriptors alive even when the page that requested the job is destroyed.
    const int fd = dup(readNumber(env, value));
    mw::require(fd >= 0, "无法打开授权文件");
    return fd;
}

napi_value toObject(napi_env env, const mw::Info& info)
{
    napi_value object = nullptr, fields = nullptr;
    napi_create_object(env, &object);
    napi_set_named_property(env, object, "stamp", text(env, info.stamp));
    napi_set_named_property(env, object, "format", text(env, info.format));
    napi_set_named_property(env, object, "adamId", text(env, info.adamId));
    napi_set_named_property(env, object, "sampleRate", integer(env, info.sampleRate));
    napi_set_named_property(env, object, "bits", integer(env, info.bits));
    napi_set_named_property(env, object, "channels", integer(env, info.channels));
    napi_set_named_property(env, object, "bitrate", integer(env, info.bitrate));
    napi_set_named_property(env, object, "durationMs", integer(env, info.durationMs));
    napi_set_named_property(env, object, "size", integer(env, info.size));
    napi_set_named_property(env, object, "covers", integer(env, info.covers));
    napi_create_array_with_length(env, mw::FieldCount, &fields);
    for (size_t i = 0; i < mw::FieldCount; ++i) {
        const auto& values = info.fields[i];
        napi_value array = nullptr;
        napi_create_array_with_length(env, values.size(), &array);
        for (size_t j = 0; j < values.size(); ++j) napi_set_element(env, array, j, text(env, values[j]));
        napi_set_element(env, fields, i, array);
    }
    napi_set_named_property(env, object, "fields", fields);
    return object;
}

void execute(napi_env, void* data)
{
    auto& work = *static_cast<Work*>(data);
    try {
        switch (work.operation) {
            case Operation::Capabilities: work.encoders = mw::availableEncoders(); break;
            case Operation::Inspect: work.info = mw::inspect(work.source); break;
            case Operation::Cover: work.picture = mw::cover(work.source); break;
            case Operation::Preview:
                work.preview = mw::previewAlac(work.source, work.cache, work.request.stamp, *work.control);
                break;
            case Operation::Convert: work.output = mw::process(work.request, *work.control); break;
        }
    } catch (const mw::IncompleteCopy& error) {
        work.error = error.what();
        work.storageFault = true;
        work.incompleteCopy = true;
    } catch (const mw::StorageError& error) {
        work.error = error.what();
        work.storageFault = true;
    } catch (const std::runtime_error& error) {
        work.error = error.what();
    } catch (...) {
        work.error = "音频处理未完成";
    }
}

void unregister(const Work& work)
{
    if (work.id == 0) return;
    std::lock_guard<std::mutex> lock(registryMutex);
    auto it = registry.find(work.id);
    if (it != registry.end() && it->second == work.control) registry.erase(it);
}

void complete(napi_env env, napi_status status, void* data)
{
    std::unique_ptr<Work> work(static_cast<Work*>(data));
    unregister(*work);
    napi_value result = nullptr;
    if (status != napi_ok) work->error = "后台处理已中断";
    if (work->error.empty()) {
        if (work->operation == Operation::Capabilities) {
            result = integer(env, work->encoders);
        } else if (work->operation == Operation::Preview) {
            result = integer(env, work->preview);
        } else if (work->operation == Operation::Inspect) {
            result = toObject(env, work->info);
        } else if (work->operation == Operation::Cover) {
            void* bytes = nullptr;
            if (napi_create_arraybuffer(env, work->picture.size(), &bytes, &result) == napi_ok) {
                if (!work->picture.empty()) std::memcpy(bytes, work->picture.data(), work->picture.size());
            } else {
                work->error = "封面过大";
            }
        } else {
            result = text(env, work->output);
        }
    }
    if (work->error.empty()) {
        // Transfer ownership only after the result has reached ArkTS.
        if (napi_resolve_deferred(env, work->promise, result) == napi_ok) work->preview = -1;
    } else {
        napi_create_error(env, nullptr, text(env, work->error), &result);
        if (work->storageFault) {
            napi_value flag = nullptr;
            napi_get_boolean(env, true, &flag);
            napi_set_named_property(env, result, "storageFault", flag);
            if (work->incompleteCopy) napi_set_named_property(env, result, "incompleteCopy", flag);
        }
        napi_reject_deferred(env, work->promise, result);
    }
    napi_delete_async_work(env, work->handle);
}

void readRequest(napi_env env, const napi_value* argv, Work& work)
{
    work.cache = descriptor(env, argv[1]);
    work.directory = descriptor(env, argv[2]);
    work.id = readNumber(env, argv[3]);
    mw::require(work.id > 0, "无效任务编号");
    auto option = [env, argv](const char* field) {
        napi_value value = nullptr;
        mw::require(napi_get_named_property(env, argv[4], field, &value) == napi_ok, "任务参数缺失");
        return value;
    };
    work.request = {work.source, work.cache, work.directory, readText(env, option("stamp"), 256),
                    readText(env, option("mode"), 16), readText(env, option("stem"), 180),
                    readNumber(env, option("compression"))};
    const auto edits = option("edits");
    uint32_t length = 0;
    mw::require(napi_get_array_length(env, edits, &length) == napi_ok && length == mw::FieldCount,
                "修改字段数量无效");
    for (size_t i = 0; i < mw::FieldCount; ++i) {
        napi_value value = nullptr;
        mw::require(napi_get_element(env, edits, i, &value) == napi_ok, "修改字段缺失");
        work.request.edits[i] = readText(env, value, i == mw::FieldCount - 1 ? 1024 * 1024 : 4096);
    }
    work.request.sourcePath = readText(env, option("sourcePath"), 4096);
    work.request.libraryPath = readText(env, option("libraryPath"), 4096);
    work.request.libraryKey = readText(env, option("libraryKey"), 128);
    work.request.destinationPath = readText(env, option("destinationPath"), 4096);
    work.request.sampleRate = readNumber(env, option("sampleRate"));
    work.request.bitDepth = readNumber(env, option("bitDepth"));
    work.request.firstTick = readNumber(env, option("firstTick"));
    work.request.endTick = readNumber(env, option("endTick"));
    if (readNumber(env, option("picture")) >= 0) {
        work.request.picture = descriptor(env, option("picture"));
        work.request.pictureStamp = readText(env, option("pictureStamp"), 256);
    }
    mw::require(napi_get_value_bool(env, option("delivery"), &work.request.delivery) == napi_ok, "无效的下载选项");
    if (work.request.mode == "archive" || work.request.delivery) {
        work.request.folders[0] = readText(env, option("artistFolder"), 180);
        work.request.folders[1] = readText(env, option("albumFolder"), 180);
    }
    work.control = std::make_shared<mw::Control>();
    std::lock_guard<std::mutex> lock(registryMutex);
    mw::require(registry.emplace(work.id, work.control).second, "任务已在执行");
}

template<Operation Op>
napi_value start(napi_env env, napi_callback_info info)
{
    auto work = std::make_unique<Work>(Op);
    try {
        constexpr size_t expected = Op == Operation::Convert ? 5 :
            (Op == Operation::Preview ? 4 : (Op == Operation::Capabilities ? 0 : 1));
        size_t count = expected;
        napi_value argv[expected ? expected : 1]{};
        mw::require(napi_get_cb_info(env, info, &count, argv, nullptr, nullptr) == napi_ok && count == expected,
                    "音频参数缺失");
        if constexpr (Op != Operation::Capabilities) work->source = descriptor(env, argv[0]);
        if constexpr (Op == Operation::Convert) readRequest(env, argv, *work);
        if constexpr (Op == Operation::Preview) {
            work->cache = descriptor(env, argv[1]);
            work->id = readNumber(env, argv[2]);
            mw::require(work->id < 0, "试听编号无效");
            work->request.stamp = readText(env, argv[3], 256);
            work->control = std::make_shared<mw::Control>();
            std::lock_guard<std::mutex> lock(registryMutex);
            mw::require(registry.emplace(work->id, work->control).second, "重复试听请求");
        }
        napi_value promise = nullptr;
        mw::require(napi_create_promise(env, &work->promise, &promise) == napi_ok &&
            napi_create_async_work(env, nullptr, text(env, "MusicWorkbenchAudio"), execute,
                                   complete, work.get(), &work->handle) == napi_ok &&
            napi_queue_async_work(env, work->handle) == napi_ok, "无法启动音频任务");
        work.release();
        return promise;
    } catch (const std::exception& error) {
        unregister(*work);
        if (work->handle) napi_delete_async_work(env, work->handle);
        napi_throw_error(env, nullptr, error.what());
        return nullptr;
    }
}

napi_value control(napi_env env, napi_callback_info info)
{
    size_t count = 2;
    napi_value argv[2]{};
    try {
        mw::require(napi_get_cb_info(env, info, &count, argv, nullptr, nullptr) == napi_ok &&
            count == 2, "控制参数缺失");
        const int id = readNumber(env, argv[0]);
        const auto action = readText(env, argv[1], 12);
        std::shared_ptr<mw::Control> current;
        {
            std::lock_guard<std::mutex> lock(registryMutex);
            const auto it = registry.find(id);
            if (it != registry.end()) current = it->second;
        }
        if (!current) return integer(env, -1);
        if (action == "cancel") current->cancel();
        else if (action == "pause") current->pause(true);
        else if (action == "resume") current->pause(false);
        return integer(env, current->percent());
    } catch (const std::exception& error) {
        napi_throw_error(env, nullptr, error.what());
        return nullptr;
    }
}

template<bool Directory>
napi_value fileKey(napi_env env, napi_callback_info info)
{
    // Keep 64-bit inode and device numbers out of JS floating-point arithmetic.
    size_t count = 1;
    napi_value argv[1]{};
    try {
        mw::require(napi_get_cb_info(env, info, &count, argv, nullptr, nullptr) == napi_ok && count == 1,
                    "缺少文件句柄");
        if constexpr (!Directory) return text(env, mw::stamp(readNumber(env, argv[0])));
        const auto status = mw::fileStatus(readNumber(env, argv[0]));
        mw::require(S_ISDIR(status.st_mode), "所选路径不是目录");
        return text(env, std::to_string(status.st_dev) + "/" + std::to_string(status.st_ino));
    } catch (const std::exception& error) {
        napi_throw_error(env, nullptr, error.what());
        return nullptr;
    }
}

napi_value downloadChild(napi_env env, napi_callback_info info)
{
    size_t count = 3;
    napi_value argv[3]{};
    try {
        mw::require(napi_get_cb_info(env, info, &count, argv, nullptr, nullptr) == napi_ok && count == 3,
            "查重参数有误");
        return integer(env, mw::downloadChild(readNumber(env, argv[0]), readText(env, argv[1], 4096),
            readText(env, argv[2], 4096)));
    } catch (const std::exception& error) {
        napi_throw_error(env, nullptr, error.what());
        return nullptr;
    }
}

napi_value stage(napi_env env, napi_callback_info info)
{
    size_t count = 6;
    napi_value argv[6]{};
    double bytes = 0;
    try {
        mw::require(napi_get_cb_info(env, info, &count, argv, nullptr, nullptr) == napi_ok && count == 6 &&
            napi_get_value_double(env, argv[4], &bytes) == napi_ok && bytes >= 0 && bytes <= 8589934592.0 &&
            std::floor(bytes) == bytes, "下载文件参数错误");
        const int fd = mw::downloadStage(readNumber(env, argv[0]), readText(env, argv[1], 4096),
            readText(env, argv[2], 32), readNumber(env, argv[3]), static_cast<int64_t>(bytes), readText(env, argv[5], 10));
        return integer(env, fd);
    } catch (const std::exception& error) {
        napi_throw_error(env, nullptr, error.what());
        return nullptr;
    }
}

napi_value versions(napi_env env, napi_callback_info)
{
    return text(env, mw::versions());
}

napi_value init(napi_env env, napi_value exports)
{
    napi_property_descriptor methods[] = {
        {"versions", nullptr, versions, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"downloadChild", nullptr, downloadChild, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"downloadStage", nullptr, stage, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"fileStamp", nullptr, fileKey<false>, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"directoryKey", nullptr, fileKey<true>, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"encoders", nullptr, start<Operation::Capabilities>, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"inspect", nullptr, start<Operation::Inspect>, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"cover", nullptr, start<Operation::Cover>, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"previewAlac", nullptr, start<Operation::Preview>, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"run", nullptr, start<Operation::Convert>, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"control", nullptr, control, nullptr, nullptr, nullptr, napi_default, nullptr}
    };
    napi_define_properties(env, exports, sizeof(methods) / sizeof(methods[0]), methods);
    return exports;
}
napi_module module = {1, 0, nullptr, init, "workbench", nullptr, {0}};
} // namespace

extern "C" __attribute__((constructor)) void RegisterWorkbench()
{
    napi_module_register(&module);
}
