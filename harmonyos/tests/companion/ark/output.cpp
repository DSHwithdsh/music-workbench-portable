// The PC document provider has rejected exclusive rename in simulator tests.
// Never fall back to overwriting a name supplied by the service or the user.
#include <napi/native_api.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <unistd.h>
#include <cerrno>
#include <stdexcept>
#include <string>

namespace {
void check(bool condition, const char* message)
{
    if (!condition) throw std::runtime_error(message);
}

std::string stringArg(napi_env env, napi_value value)
{
    size_t len = 0;
    check(napi_get_value_string_utf8(env, value, nullptr, 0, &len) == napi_ok && len > 0 && len < 4096,
        "文件参数无效");
    std::string text(len, '\0');
    check(napi_get_value_string_utf8(env, value, text.data(), len + 1, &len) == napi_ok &&
        text.find('\0') == std::string::npos, "路径无效");
    return text;
}

int number(napi_env env, napi_value arg)
{
    int32_t value = 0;
    check(napi_get_value_int32(env, arg, &value) == napi_ok && value >= 0, "数字参数无效");
    return value;
}

void identity(int fd, int parent, const char* path, bool folder)
{
    struct stat live{}, original{};
    check(fstat(fd, &original) == 0 && fstatat(parent, path, &live, AT_SYMLINK_NOFOLLOW) == 0 &&
        live.st_dev == original.st_dev && live.st_ino == original.st_ino &&
        (folder ? S_ISDIR(live.st_mode) : (S_ISREG(live.st_mode) && live.st_nlink == 1)),
        folder ? "输出目录已断开或被替换" : "文件已移走、链接或被替换");
}

enum class Op { Create, Verify, Rewind, Discard };

template<Op op>
napi_value call(napi_env env, napi_callback_info info)
{
    try {
        size_t count = 6;
        napi_value args[6]{};
        check(napi_get_cb_info(env, info, &count, args, nullptr, nullptr) == napi_ok &&
            count == (op == Op::Create ? 5U : 6U), "缺少参数");
        const int dir = number(env, args[0]);
        const auto path = stringArg(env, args[1]);
        const auto id = stringArg(env, args[2]);
        bool part = false;
        check(napi_get_value_bool(env, args[3], &part) == napi_ok && id.size() == 32 &&
            id.find_first_not_of("0123456789abcdef") == std::string::npos && path[0] == '/', "测试任务无效");
        const std::string name = "MWB-" + id + (part ? ".wav.part" : ".wav");
        const int size = number(env, args[4]);
        identity(dir, AT_FDCWD, path.c_str(), true);
        napi_value result;
        if constexpr (op == Op::Create) {
            check(size == 7056044 || size == 31752044, "测试长度无效");
            struct statvfs space{};
            check(fstatvfs(dir, &space) == 0 && space.f_frsize && space.f_blocks, "无法确认输出空间");
            const uint64_t need = uint64_t(size) * (part ? 2 : 1) + 1048576;
            check(space.f_bavail >= (need + space.f_frsize - 1) / space.f_frsize, "输出空间不足");
            const int fd = openat(dir, name.c_str(), O_CREAT | O_EXCL | O_RDWR | O_CLOEXEC | O_NOFOLLOW, 0600);
            check(fd >= 0, errno == EEXIST ? "同名文件已存在，未覆盖" : "无法独占创建，请检查目录和授权");
            if (napi_create_int32(env, fd, &result) != napi_ok) {
                close(fd);
                throw std::runtime_error("无法返回新文件");
            }
        } else {
            const int fd = number(env, args[5]);
            identity(fd, dir, name.c_str(), false);
            struct stat file{};
            check(fstat(fd, &file) == 0 && file.st_size == size, "文件长度变化，停止写入");
            if constexpr (op == Op::Rewind) {
                check(lseek(fd, 0, SEEK_SET) == 0, "无法回读成品");
            } else if constexpr (op == Op::Discard) {
                check(part && unlinkat(dir, name.c_str(), 0) == 0, "临时文件未清除，请手动核对");
            }
            napi_get_undefined(env, &result);
        }
        return result;
    } catch (const std::exception& error) {
        napi_throw_error(env, nullptr, error.what());
        return nullptr;
    }
}

napi_value init(napi_env env, napi_value exports)
{
    const napi_property_descriptor functions[] = {
        {"openNew", nullptr, call<Op::Create>, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"verify", nullptr, call<Op::Verify>, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"rewind", nullptr, call<Op::Rewind>, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"discard", nullptr, call<Op::Discard>, nullptr, nullptr, nullptr, napi_default, nullptr},
    };
    napi_define_properties(env, exports, sizeof(functions)/sizeof(functions[0]), functions);
    return exports;
}
napi_module module = {1, 0, nullptr, init, "probe_io", nullptr, {0}};
} // namespace

extern "C" __attribute__((constructor)) void RegisterProbeIo()
{
    napi_module_register(&module);
}
