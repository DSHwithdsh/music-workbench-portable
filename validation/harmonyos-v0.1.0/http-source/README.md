# 直连下载测试样例

这里的两份音频都由程序合成，可以下载和转码测试。没有录音、真实曲库编号、用户路径、服务器地址或凭据。

## 《落日回旋》 · 3 分 12 秒

将[固定版本的清单地址](https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/3859ba67e141c691a24a939607727261cb4199fc/validation/harmonyos-v0.1.0/http-source/full.json)粘贴到「下载与任务 → 音乐下载 → 导入已有下载 → 通过清单链接」，令牌留空。详见[完整操作和校验记录](../full-track.md)。

[整曲清单](full.json)指向同目录下的 [rondo.flac](rondo.flac)。80 小节、每分钟 100 拍，最后一小节单独收尾。为减少公开样例体积，采用 22050 Hz、16 位、单声道，共 4233600 帧。直接下载需要 9 段。清单中的 `durationMs` 为 192000。

在仓库根目录用 `python3 -B harmonyos/tests/full_track.py sample <新目录> <ffmpeg路径>` 可分别生成 FLAC 和清单。使用 FFmpeg 8.1.4。相同脚本的 `create` 命令用于生成本机测试的 44100 Hz 双声道 ALAC。

## 《四个音符》 · 2 秒

[第一版 HTTPS 清单](sample.json)对应一段双声道 WAV。C、E、G、高音 C 各持续半秒，44.1 kHz、16 位，352844 字节。使用普通的 HTTPS 分段下载需要两段。

最简单的用法是在「下载与任务 → 导入已有下载 → 通过清单链接」粘贴 [sample.json 的原始地址](https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/6a5fb383fb8cffa13e279bc4df0cdb1b8812196c/validation/harmonyos-v0.1.0/http-source/sample.json)，点击「读取并核对」。[实测步骤](../direct.md)中还保留了手动指定目录的方法。

在空白位置重新生成可运行 `python3 -B make_sample.py <尚不存在的输出目录>`。核对 `sample.json` 中的文件字节数和 SHA-256。使用 `--origin` 的服务可将此目录作为固定的 HTTPS 文件根，原生直连则由用户在主应用内指定所在目录。保留中文、空格、`#`、`&` 和 `%` 的原始文件名。
