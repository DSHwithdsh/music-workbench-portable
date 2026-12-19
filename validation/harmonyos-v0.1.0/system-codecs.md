# 原生系统音频编码

2026-12-19 · HarmonyOS PC 2in1 MateBook Pro 模拟器 7.0.0.107（API 26）· ARM64。系统通过 OH_AVCodec_GetCapability 返回 AAC 和 MP3 编码能力。当前仅向这两种编码器传入 16 位小端整数 PCM，44.1 / 48 kHz，单声道或双声道。FLAC 输入先用 libFLAC 解码到应用专用无名暂存文件。系统未列出的预设不显示。设备拒绝具体参数时显示作业失败，不切换编码或覆盖原件。

## 实测

从系统文件夹选择器导入测试目录，在本地转码页切换预设并实际入队。编码修复后的调试包 SHA-256 为 `4df197cd4c68f65979d22ebdd0e19b21874af9b237a7a282a39783582da4fd81`。以下均为该构建的产物，后续界面措辞单独修订。

| 原件 | 产物 | 校验 |
| --- | --- | --- |
| 30 s WAV，44.1 kHz，双声道，文件名含中文、空格、井号、与号、百分号 | AAC-LC 128 / 256 / 320（M4A）与 MP3 320 | FFmpeg 8.1.4 全程解码 4/4，MP3 320000 b/s，AAC 实测 141737 / 137639 / 149921 b/s |
| 24 s FLAC，48 kHz，双声道，多值艺术家、封面、内嵌歌词 | 同上 4 个预设 | 4/4 解码，MP3 320000 b/s，AAC 实测 145404 / 96145 / 101690 b/s。TagLib 重读九类标签、双艺术家、1 张 1807 字节 PNG 均保留。应用校验封面字节，FFprobe 对 M4A 只列出首位艺术家，不能保证所有播放器都展示第二位 |
| 4 段约 3 s 的扫频 WAV，44.1 / 48 kHz × 单 / 双声道，无淡出，尾部刻意不对齐帧边界 | 每段各 4 个预设 | 16/16 解码，单声道保持 1 个声道；逐声道对齐后整段与最后 0.5 s 均通过信号误差阈值 |

这 24 个产物的解码延迟实测为 AAC 1024、MP3 2257 个采样帧。对齐后尾部余量分别为 0–795、47–1186 帧。未实现无缝播放补偿。采用设备系统的 AAC 可变码率，预设为请求值，实际码率会随内容和编码器变化，三档结果并不保证单调。没有对有损编码作 PCM 相等或听感结论。

## 复现与回归

- [华为音频同步编码](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-Guides/synchronous-audio-encoding/)自 API 20 支持。AAC 输出逐帧校验 ADTS，取原始访问单元按采样数生成时间戳，交给[系统封装器](https://developer.huawei.com/consumer/cn/doc/harmonyos-Guides/audio-video-muxer/)写 M4A。MP3 分片按 MPEG-1 Layer III 帧边界检查和收尾。
- 首次编码的 MP3 时长正常但 FFmpeg 严格解码报 `Header missing`。系统 EOS 输出出现与上一包相同的时间戳和长度。AAC 也可重复早先包。修复为跳过 EOS 的残留内容，输入端补静音排空延迟，再保留足够数量的完整帧。宿主单测覆盖截断、错帧头、过长残留、跨缓冲区与填充位。
- 用 `tests/make_fixtures.py`、`tests/make_codec_edges.py` 在隔离目录生成音频，将产物取回宿主后执行下列命令。输入 `core_test` 为宿主驱动，FFmpeg 和 FFprobe 仅作独立检验。`-xerror` 遇到解码错误立即失败。信号检查以合成样本的非静音区间对齐，整段和最后 0.5 秒每 13 个采样取一点，要求每声道信号能量大于误差能量 30 倍。

```sh
python3 tests/check_encoded.py "$HOST/core_test" "$FIXTURES/潮汐.flac" "$OUTPUT"/潮汐*.m4a "$OUTPUT"/潮汐*.mp3
python3 tests/check_encoded.py "$HOST/core_test" "$EDGES/终点 44100-1.wav" "$OUTPUT"/"终点 44100-1"*.mp3
```

实际硬件的编码器供应、码率策略和缓冲区行为待真机确认。
