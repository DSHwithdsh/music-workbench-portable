# 原生系统音频编码

2026-12-19 · HarmonyOS PC 2in1 MateBook Pro 模拟器 7.0.0.107（API 26）· ARM64。系统通过 OH_AVCodec_GetCapability 返回 AAC 和 MP3 编码能力。当前仅向这两种编码器传入 16 位小端整数 PCM，44.1 / 48 kHz，单声道或双声道。FLAC 输入先用 libFLAC 解码到应用专用无名暂存文件。系统未列出的预设不显示。设备拒绝具体参数时显示作业失败，不切换编码或覆盖原件。

## 实测

从系统文件夹选择器导入测试目录，在本地转码页切换预设并实际入队。编码修复后的调试包 SHA-256 为 `4df197cd4c68f65979d22ebdd0e19b21874af9b237a7a282a39783582da4fd81`。以下均为该构建的产物，后续界面措辞单独修订。

| 原件 | 产物 | 校验 |
| --- | --- | --- |
| 30 s WAV，44.1 kHz，双声道，文件名含中文、空格、井号、与号、百分号 | AAC-LC 128 / 256 / 320（M4A）与 MP3 320 | FFmpeg 8.1.4 全程解码 4/4，MP3 320000 b/s，AAC 实测 141737 / 137639 / 149921 b/s |
| 24 s FLAC，48 kHz，双声道，多值艺术家、封面、内嵌歌词 | 同上 4 个预设 | 4/4 解码，MP3 320000 b/s，AAC 实测 145404 / 96145 / 101690 b/s。TagLib 重读九类标签、双艺术家、1 张 1807 字节 PNG 均保留。应用校验封面字节，FFprobe 对 M4A 只列出首位艺术家，不能保证所有播放器都展示第二位 |
| 4 段约 3 s 的扫频 WAV，44.1 / 48 kHz × 单 / 双声道，无淡出，尾部刻意不对齐帧边界 | 每段各 4 个预设 | 16/16 解码，单声道保持 1 个声道；逐声道对齐后整段与最后 0.5 s 均通过信号误差阈值 |

这 24 个产物的解码延迟实测为 AAC 1024、MP3 2257 个采样帧。对齐后尾部余量分别为 0–795、47–1186 帧。当时未做播放范围补偿。后续 [AAC 播放时间复测](aac-playback.md) 已调整 MP4 时间线。采用设备系统的 AAC 可变码率，预设为请求值，实际码率会随内容和编码器变化，三档结果并不保证单调。没有对有损编码作 PCM 相等或听感结论。

## 复现与回归

- [华为音频同步编码](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-Guides/synchronous-audio-encoding/)自 API 20 支持。AAC 输出逐帧校验 ADTS，取原始访问单元按采样数生成时间戳，交给[系统封装器](https://developer.huawei.com/consumer/cn/doc/harmonyos-Guides/audio-video-muxer/)写 M4A。MP3 分片按 MPEG-1 Layer III 帧边界检查和收尾。
- 首次编码的 MP3 时长正常但 FFmpeg 严格解码报 `Header missing`。系统 EOS 输出出现与上一包相同的时间戳和长度。AAC 也可重复早先包。修复为跳过 EOS 的残留内容，输入端补静音排空延迟，再保留足够数量的完整帧。宿主单测覆盖截断、错帧头、过长残留、跨缓冲区与填充位。
- 用 `tests/make_fixtures.py`、`tests/make_codec_edges.py` 在隔离目录生成音频，将产物取回宿主后执行下列命令。输入 `core_test` 为宿主驱动，FFmpeg 和 FFprobe 仅作独立检验。`-xerror` 遇到解码错误立即失败。信号检查以合成样本的非静音区间对齐，整段和最后 0.5 秒每 13 个采样取一点，要求每声道信号能量大于误差能量 30 倍。

```sh
python3 tests/check_encoded.py "$HOST/core_test" "$FIXTURES/潮汐.flac" "$OUTPUT"/潮汐*.m4a "$OUTPUT"/潮汐*.mp3
python3 tests/check_encoded.py "$HOST/core_test" "$EDGES/终点 44100-1.wav" "$OUTPUT"/"终点 44100-1"*.mp3
```

实际硬件的编码器供应、码率策略和缓冲区行为待真机确认。

## 兼容 API 20 的 AAC 封装修正

此前使用系统封装器的记录作为历史基线保留。[低版本实测](emulator-20.md)中，24 秒、48 kHz 双声道输入共 1,152,000 帧，AAC-LC 编码延迟为 1024。原 M4A 头记录 1126 个访问单元，音轨时长却仅为 1,152,000 个采样点。FFprobe 最后可见的音频包 PTS 是 1,150,976。文件大小、状态、按毫秒估算的时长都无法检出此次尾部截断。

- 修正后使用 HarmonyOS OH_AudioCodec 编码。对每个 ADTS 访问单元核对 LC、采样率、声道和帧长度。复用本应用已链接的 FFmpeg libavformat，通过文件描述符写 M4A，以采样率为时基，对每包写入确切的 PTS、DTS、1024 帧时长，移除 OH_AVMuxer 链接。写完标签后重新读取主音轨和所有音频包，校验总帧数、音轨时长、时间戳连续性、末帧和 I/O 状态，不通过时不发布文件。
- API 20 调试 HAP SHA-256 为 `9a623473ee107847853aa1f5cc964b09ab52a20bb5e82ea4d64f9dd1ac61ad77`。30 秒 WAV 44.1 kHz、24 秒 FLAC 48 kHz、12 秒 ALAC 44.1 kHz 各转 AAC-LC 128、256、320，独立解码检查 9/9 通过，按源文件顺序对齐后分别余 8、0、208 帧。三种 48 kHz 结果末包 PTS 均能到 1,152,000，音轨共 1,153,024 帧。以上仍包含 1024 帧编码延迟，未宣称无缝播放。
- 原故障产物由宿主驱动 `check-aac` 明确拒绝。给 `tools/test.sh` 设置 `MWB_TEST_FFMPEG` 为宿主 FFmpeg 可执行文件路径，可重跑[封装单测](../../harmonyos/tests/test_aac.py)。44.1 与 48 kHz、单声道与双声道、整帧和差一个采样、原问题长度，共 13 组 ADTS 与封装结果逐样本相同。39 个错误帧头、截断、错误时长测试全部拒绝。此比较只证明封装未再次损失采样，不表示 AAC 与其无损来源逐样本一致。

## 两个系统上的尾帧回归

修复后，在 API 20 的专用输出目录和 API 26 的专用输出目录分别重做以下组合。API 26 此轮 HAP 的 SHA-256 为 `b8f6aca1c91e503615c8fb7bac8079fd75014ef272f5a5ae3c96d0c8278fcea8`。使用同一份 [check_encoded.py](../../harmonyos/tests/check_encoded.py)、独立 FFmpeg 8.1.4 与宿主 TagLib 核对。每台模拟器均通过 25/25。

| 输入 | 预设和结果 |
| --- | --- |
| 30 秒 WAV、24 秒 FLAC、12 秒 ALAC | 每种 AAC-LC 128 / 256 / 320 共 9 份。编码延迟 1024，扣除后各组余 8、0、208 帧。48 kHz 文件最后一个包的 PTS 为 1,152,000，持续 1024 帧 |
| 四段尾部不对齐的 44.1、48 kHz 单声道和双声道扫频 | 每段三档 AAC-LC 和一档 MP3 320，共 16 份。完整解码、头尾信号、声道、采样率、标签及图片检查通过 |

预设码率是请求值。不同预设下合成 FLAC 实测 AAC 平均码率约 96–145 kb/s，不能把 UI 中的数字作为实际输出保证。未对硬件听感作判断。
