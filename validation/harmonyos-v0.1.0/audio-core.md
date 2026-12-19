# 原生媒体核心测试

2026-12-19，宿主为 Apple Silicon。与 HAP 共用 C++17、TagLib 2.3.2、libFLAC 1.5.0，宿主测试程序不包含 ArkUI 或 Node-API。只使用 `tests/test_core.py`、`tests/make_fixtures.py` 和 `tests/large_file.py` 合成的样本。无真实媒体、账户及用户日志。

## 宿主侧

从 `harmonyos/` 的 APFS 镜像副本执行，准备依赖后使用 DevEco 随附 CMake、Ninja 与 Apple Clang。`$TEST_ROOT` 为测试专用空目录。以下使用 macOS 的编译器路径。

```sh
python3 tools/prepare.py
cmake -S entry/src/main/cpp -B "$TEST_ROOT/host" -G Ninja \
  -DCMAKE_C_COMPILER=/usr/bin/clang -DCMAKE_CXX_COMPILER=/usr/bin/clang++ \
  -DCMAKE_BUILD_TYPE=RelWithDebInfo
cmake --build "$TEST_ROOT/host" --target core_test -j 4
python3 tests/test_core.py "$TEST_ROOT/host/core_test"
python3 tests/large_file.py "$TEST_ROOT/host/core_test"
```

- 直接在 RC20 的 exFAT 临时目录和同盘 APFS 映像内各运行一次基础用例，进程均返回 0，输出逐字节相同，见 [host-core.txt](host-core.txt)。两次均含中文、空格、百分号、井号、方括号、& 和 emoji。测试输出中四元组依次为声道数、样本字节数、采样率和帧数，随后为原始交错 PCM 的 SHA-256。
- 往返覆盖 8/16/24/32 位整数 PCM，含单声道、双声道、奇数长度和正负边界。FLAC 多值艺术家、PNG 封面、歌词与自定义标签通过副本保留测试。还验证 WAV 写歌词、LRC 导出、跨格式封面与标签、同名避让、暂停、恢复、取消、过期标识、路径和参数拒绝、伪造或截断的流。各失败用例未留下新成品。
- [host-large.json](host-large.json) 记录 600 秒、双声道、96 kHz、24 位输入的两次转换。源文件 345,600,044 字节，FLAC 为 54,653,956 字节。原件全文件哈希没变，回转 PCM 哈希及形状一致。耗时包括编码或解码、校验、写出和同步。峰值为 macOS `getrusage(RUSAGE_CHILDREN)` 观测的子进程最大常驻量，单次观测不能代替整机性能统计。

## 官方 PC 模拟器初测

首轮音频界面经 Hvigor 编译并在 API 26 模拟器运行。用系统选择器扫描 MWB-Audio，读到 WAV、两首 FLAC、AAC 和 ALAC。选输出目录后发现按钮未立即更新，切换页面再返回后完成下列转码。另行修复并重验控件状态。使用 hdc 将成品取回外置测试盘，独立的 FFmpeg 8.1.4 对每对文件执行 `ffmpeg -v error -i FILE -map 0:a:0 -c:a pcm_FORMAT -f FORMAT - | shasum -a 256`。每一对的两个摘要分别相同。

| 合成音频 | 转码方向 | 输出字节 | 统一解码 | PCM SHA-256 |
| --- | --- | ---: | --- | --- |
| 01 - 晨光 #1 & 100% | 44.1 kHz 16 位 WAV → FLAC | 756542 | s16le | `9b3052e314bdb1b2fee6400a8aafdac02570bdeb7f4d14048749c222c0703474` |
| 潮汐 | 48 kHz 16 位 FLAC → WAV | 4611278 | s32le | `70cf8b80673a3ae6a8c92ae021af46ee5a85710b792c7c4ca1f5016faac68436` |
| 蓝色时刻 | 96 kHz 24 位 FLAC → WAV | 9219276 | s32le | `8348f059869251f777570073a88c992e834887baa9a5ec271ee37b778686b77b` |

这是模拟器的内部虚拟存储。宿主 exFAT 成功不代表已在鸿蒙 PC 真机上挂载过外置盘。

## CUE 增量回归

参照两端 freac_engine.parse_cue，限定用户在音乐库中明确选中的同名 WAV / FLAC 和单文件 AUDIO 分轨表。使用 INDEX 01，INDEX 00 间隙归前一首。按每秒 75 个时间单位将相邻边界映射到同一个样本位置。输入分轨表由用户选择，程序不会根据 FILE 打开任意路径。排队中再检查分轨表内容和源音频标识。支持 UTF-8，另有 GBK、Windows-1252 解码回退，后两种编码尚未在 PC 镜像中逐一验收。

- 宿主测试 4 种 PCM 规格 × WAV / FLAC 输入 × WAV / FLAC 输出 × 5 个片段，共 80 个文件。逐个与对应原始切片比较，再做 16 次整轨重拼，全部一致。覆盖 22051 Hz、极短片段、跨块切点和最后一帧。地址和未定义行为检查器版本也通过。解析器另测重复编号、倒序、越界、缺 INDEX 01、多文件和路径不符。
- API 26 模拟器，开发包 SHA-256 为 `0e00a93c50ae7211acc69b9a7ab7ff6d57877e36e90f73a01edcc96e3c1dfe8d`。用 make_fixtures.py 的海岸线.cue 切分 24 秒、48 kHz 16 位双声道潮汐.flac。三首输出均保留两个艺术家、原 PNG 封面，依次写入曲名与编号。独立 FFmpeg 按 s32le 解码后按顺序连接，与整轨解码结果按字节相等，共 1,152,000 帧，SHA-256 同上方“潮汐”。

| 新文件 | INDEX 01 | 样本帧 | 文件字节 |
| --- | --- | ---: | ---: |
| 前奏.flac | 00:00:00 | 392320 | 214320 |
| 波浪.flac | 00:08:13 | 519040 | 284020 |
| 尾声.flac | 00:18:74 | 240640 | 134484 |
