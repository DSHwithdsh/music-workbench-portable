#include "local_media.h"
#include <fileref.h>
#include <flacproperties.h>
#include <mp4properties.h>
#include <mp4file.h>
#include <mp4tag.h>
#include <mp4item.h>
#include <mpegproperties.h>
#include <opusproperties.h>
#include <tfilestream.h>
#include <tpropertymap.h>
#include <tvariant.h>
#include <wavpackproperties.h>
#include <wavproperties.h>
#include <algorithm>
#include <cstring>

namespace mw {
namespace {
int duplicate(int fd)
{
    OwnedFd copy(dup(fd));
    require(copy.get() >= 0 && lseek(copy.get(), 0, SEEK_SET) == 0, "无法定位音频数据");
    return copy.release();
}

// FileStream closes the duplicate. ArkTS keeps ownership of the original descriptor.
class AudioFile {
public:
    explicit AudioFile(int fd, bool writable = false)
        : stream(duplicate(fd), !writable), file(&stream, true, TagLib::AudioProperties::Fast)
    {
        require(stream.isOpen() && !file.isNull() && file.audioProperties(), "无法识别音频格式或标签");
    }
    TagLib::FileStream stream;
    TagLib::FileRef file;
};

using Pictures = TagLib::List<TagLib::VariantMap>;
Pictures artwork(TagLib::FileRef& file)
{
    if (!file.complexPropertyKeys().contains("PICTURE")) return {};
    return file.complexProperties("PICTURE");
}

std::string identify(TagLib::AudioProperties* audio, int& bits)
{
    if (auto f = dynamic_cast<TagLib::FLAC::Properties*>(audio)) {
        bits = f->bitsPerSample();
        return "FLAC";
    }
    if (auto w = dynamic_cast<TagLib::RIFF::WAV::Properties*>(audio)) {
        bits = w->bitsPerSample();
        return "WAV";
    }
    if (auto m = dynamic_cast<TagLib::MP4::Properties*>(audio)) {
        if (m->codec() == TagLib::MP4::Properties::ALAC) {
            bits = m->bitsPerSample();
            return "ALAC";
        }
        return m->codec() == TagLib::MP4::Properties::AAC ? "AAC" : "M4A";
    }
    if (auto wv = dynamic_cast<TagLib::WavPack::Properties*>(audio)) {
        bits = wv->bitsPerSample();
        return "WavPack";
    }
    if (dynamic_cast<TagLib::Ogg::Opus::Properties*>(audio)) return "Opus";
    if (dynamic_cast<TagLib::MPEG::Properties*>(audio)) return "MP3";
    throw std::runtime_error("暂不支持此音频格式");
}

TagLib::VariantMap loadPicture(int fd)
{
    const auto size = fileStatus(fd).st_size;
    require(size >= 24 && size <= 8 * 1024 * 1024, "请选择 8 MiB 内的 PNG 或 JPEG 图片");
    std::vector<uint8_t> data(size);
    readAt(fd, data.data(), data.size(), 0);
    const uint8_t pngSignature[8] = {137,80,78,71,13,10,26,10};
    const bool png = std::memcmp(data.data(), pngSignature, 8) == 0 &&
        std::memcmp(data.data() + size - 8, "IEND", 4) == 0;
    const bool jpeg = data[0] == 255 && data[1] == 216 && data[2] == 255 &&
        data[size - 2] == 255 && data[size - 1] == 217;
    require(png || jpeg, "请选择完整的 PNG 或 JPEG 图片");
    TagLib::VariantMap result;
    result.insert("pictureType", TagLib::String("Front Cover"));
    result.insert("description", TagLib::String(""));
    result.insert("mimeType", TagLib::String(png ? "image/png" : "image/jpeg"));
    result.insert("data", TagLib::ByteVector(reinterpret_cast<const char*>(data.data()),
        static_cast<unsigned int>(data.size())));
    return result;
}

void verifyTags(int output, const TagLib::PropertyMap& desired, const Pictures& covers)
{
    AudioFile result(output);
    const auto props = result.file.properties();
    for (const auto* key : Fields) {
        // A container may add a DATE tag or normalize a blank field, but no requested value may disappear.
        if (!desired.value(key).isEmpty()) {
            require(props.value(key) == desired.value(key), "目标格式无法完整保留标签，已停止输出");
        }
    }
    const auto after = artwork(result.file);
    require(after.size() == covers.size(), "封面数量发生变化，已停止输出");
    auto cursor = after.begin();
    for (const auto& picture : covers) {
        require(picture.value("data").toByteVector() == cursor->value("data").toByteVector(),
            "封面校验失败，已停止输出");
        ++cursor;
    }
}
} // namespace

Info inspect(int fd)
{
    Info info{};
    info.stamp = stamp(fd);
    info.size = fileStatus(fd).st_size;
    AudioFile source(fd);
    auto* audio = source.file.audioProperties();
    info.format = identify(audio, info.bits);
    info.sampleRate = audio->sampleRate();
    info.channels = audio->channels();
    info.durationMs = audio->lengthInMilliseconds();
    if (info.format == "AAC") info.durationMs = local::aacDurationMs(fd, info.durationMs);
    info.bitrate = audio->bitrate();
    require(info.channels > 0 && info.sampleRate > 0 && info.durationMs > 0, "音频流为空或已损坏");
    const auto props = source.file.properties();
    // Windows music_library.py prefers cnID, then adamId / TXXX:adamId.
    // A catalogue identifier is only a candidate for a digest comparison.
    if (auto* mp4 = dynamic_cast<TagLib::MP4::File*>(source.file.file())) {
        if (mp4->tag() && mp4->tag()->contains("cnID")) {
            const auto id = mp4->tag()->item("cnID").toLongLong();
            if (id > 0) info.adamId = std::to_string(id);
        }
    }
    for (const char* key : {"CNID", "ADAMID", "TXXX:ADAMID"}) {
        if (!info.adamId.empty()) break;
        for (const auto& entry : props.value(key)) {
            auto id = entry.to8Bit(true);
            if (!id.empty() && id.size() <= 20 && id.find_first_not_of("0123456789") == std::string::npos) {
                info.adamId = std::move(id);
                break;
            }
        }
    }
    for (size_t i = 0; i < FieldCount; ++i) {
        size_t length = 0;
        for (const auto& value : props.value(Fields[i])) {
            auto utf8 = value.to8Bit(true);
            length += utf8.size();
            require(length <= (i == FieldCount - 1 ? 1024u * 1024 : 65536u) &&
                    info.fields[i].size() < 256, "标签长度超出限制");
            if (!utf8.empty()) info.fields[i].push_back(std::move(utf8));
        }
    }
    info.covers = static_cast<int>(artwork(source.file).size());
    require(stamp(fd) == info.stamp, "读取时文件已变化，请重新导入");
    return info;
}

std::vector<uint8_t> cover(int fd)
{
    AudioFile source(fd);
    const auto pictures = artwork(source.file);
    for (const auto& picture : pictures) {
        const auto data = picture.value("data").toByteVector();
        if (data.size() > 0 && data.size() <= 12 * 1024 * 1024) {
            return {data.data(), data.data() + data.size()};
        }
    }
    return {};
}

void copyTags(int source, int output, const Edits& edits, TagMode mode, int picture)
{
    const bool editing = mode == TagMode::Edit;
    AudioFile original(source);
    const auto before = original.file.properties();
    auto covers = artwork(original.file);
    if (picture >= 0) {
        require(editing && covers.isEmpty(), "已有封面受保护，请保留原图");
        covers.append(loadPicture(picture));
    }
    TagLib::PropertyMap desired;
    if (editing) {
        desired = before;
    } else {
        for (const char* field : Fields) {
            if (before.contains(field)) desired.replace(field, before.value(field));
        }
    }
    for (size_t i = 0; i < edits.size(); ++i) {
        if (edits[i].empty()) continue;
        // Download metadata can fill a missing field in a newly transcoded copy.
        // Leave existing values, including empty/multiple user fields, intact.
        if (mode == TagMode::FillEmpty && before.contains(Fields[i])) continue;
        require(mode != TagMode::Transcode && edits[i].find('\0') == std::string::npos &&
                edits[i].size() <= (i == FieldCount - 1 ? 1024u * 1024 : 4096u), "修改的标签无效");
        require(before.value(Fields[i]).size() <= 1, "多值字段受保护，请保留原值");
        desired.replace(Fields[i], TagLib::StringList(TagLib::String(edits[i], TagLib::String::UTF8)));
    }
    if (desired.isEmpty() && covers.isEmpty()) return;
    {
        AudioFile target(output, true);
        require(!target.stream.readOnly(), "暂存文件不可写");
        const auto rejected = target.file.setProperties(desired);
        for (const char* field : Fields) {
            require(!rejected.contains(field), "目标容器不支持此标签，已停止输出");
        }
        if ((!editing || picture >= 0) && !covers.isEmpty()) {
            require(target.file.setComplexProperties("PICTURE", covers), "目标容器无法保存封面");
        }
        require(target.file.save(), "无法写入副本标签");
    }
    verifyTags(output, desired, covers);
}
} // namespace mw
