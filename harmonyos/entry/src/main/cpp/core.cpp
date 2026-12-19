#include "core.h"
#include <FLAC/format.h>
#include <taglib.h>

namespace mw {
std::string versions()
{
    return std::string("libFLAC ") + FLAC__VERSION_STRING + "  ·  TagLib " +
        std::to_string(TAGLIB_MAJOR_VERSION) + "." + std::to_string(TAGLIB_MINOR_VERSION) +
        "." + std::to_string(TAGLIB_PATCH_VERSION);
}
}
