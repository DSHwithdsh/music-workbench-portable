#include <napi/native_api.h>
#include "core.h"

namespace {
napi_value Versions(napi_env env, napi_callback_info)
{
    const std::string value = mw::versions();
    napi_value output;
    napi_create_string_utf8(env, value.data(), value.size(), &output);
    return output;
}

napi_value Init(napi_env env, napi_value exports)
{
    napi_property_descriptor methods[] = {
        {"versions", nullptr, Versions, nullptr, nullptr, nullptr, napi_default, nullptr}
    };
    napi_define_properties(env, exports, sizeof(methods) / sizeof(methods[0]), methods);
    return exports;
}

napi_module module = {1, 0, nullptr, Init, "workbench", nullptr, {0}};
}

extern "C" __attribute__((constructor)) void RegisterWorkbench()
{
    napi_module_register(&module);
}
