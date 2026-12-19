#include "internal.h"
#include <algorithm>

namespace mw {
// The system MP3 encoder can split a single MPEG frame across several buffers.
// This check runs on a private staging file before any ID3 tags are written.
// The 320k preset is MPEG-1 Layer III, with 1152 samples per channel per frame.
void finishMp3(int fd, uint32_t rate, uint32_t channels, int64_t samples, Control& control)
{
    require((rate == 44100 || rate == 48000) && (channels == 1 || channels == 2) &&
        samples > 0 && samples <= UINT32_MAX, "MP3 输入参数异常");
    const int64_t bytes = fileStatus(fd).st_size;
    // Allow for the leading empty frame and encoder/decoder delay. Input is padded
    // explicitly by the caller. Do not include an incomplete frame from the padding.
    const int64_t frames = (samples + 1151) / 1152 + 2;
    std::array<uint8_t, 32768> chunk;
    int64_t cursor = 0, begin = 0, end = 0;
    for (int64_t index = 0; index < frames; ++index) {
        if (cursor + 4 > end) {
            control.checkpoint(80);
            require(bytes - cursor >= 4, "MP3 编码提前结束");
            begin = cursor;
            end = std::min<int64_t>(bytes, begin + chunk.size());
            readAt(fd, chunk.data(), end - begin, begin);
        }
        const auto* h = chunk.data() + (cursor - begin);
        require(h[0] == 0xff && (h[1] & 0xfe) == 0xfa && (h[2] >> 4) == 14 &&
            ((h[2] >> 2) & 3) == (rate == 44100 ? 0 : 1) &&
            ((h[3] >> 6) == 3) == (channels == 1), "系统 MP3 帧格式不符合预期");
        cursor += 144 * 320000 / rate + ((h[2] >> 1) & 1);
        require(cursor <= bytes, "MP3 音频帧不完整");
    }
    require(bytes - cursor <= 6 * 1045, "MP3 尾部长度异常");
    require(ftruncate(fd, cursor) == 0, "无法完成 MP3 文件");
}
} // namespace mw
