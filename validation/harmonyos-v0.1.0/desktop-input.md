# 跨应用拖入和文件多选

2026-12-19，官方 HarmonyOS PC 2in1 API 26 模拟器，未签名调试构建。所有输入均为合成数据。

1. 用“添加文件”在系统选择器进入测试目录，选中一项，Ctrl+A 后打开。目录含两首 M4A、一首 MP3 和两张封面图片，工作台收到 3 首音频。单选文件和“扫描文件夹”分别验收。
2. [独立发送端](../../harmonyos/tests/make_drag_source.py)复制测试工程配置，移除签名和权限，生成单独包名的 ArkUI 应用，将 3 秒 WAV 写入其沙箱。发送端与工作台使用两个独立的进程和窗口。测试应用不进入工作台 HAP。
3. 通过模拟器输入工具从发送端的“拖放样本 #1.wav”执行鼠标左键拖动至工作台内容区。初测读取 0 首。UDMF 的记录主类型为 `general.audio`，条目另含 `general.file-uri`。接收端改为逐条检查 `getTypes()` 并取 `FileUri.oriUri`，路径无法直接查询时继续使用授权的 URI。对非本地地址不发起网络请求。
4. 修正后导入 1 首，AVPlayer 进度经过 1384 ms 并正常结束。用系统选择器授权的目录输出 FLAC，大小 82,267 字节。用独立 FFmpeg 分别解码发送端的原始 WAV 和从模拟器回读的 FLAC，交错 s16le 的 SHA-256 均为 `097d8b1d50c01ffebd9cafa865fe41ff58b49b6477be8ba7490e5c1a54816058`。加入明确的复制语义后重建、重装、拖入复测仍通过。
5. 仅测试这类跨应用授权和选择器多选。系统文件管理器的拖动、多文件拖动、文件夹拖动、撤权、真机外接存储及发送方退出后的授权寿命待验。

## 复现

在配置好 SDK、Node、ohpm、Hvigor 的宿主执行，参数为一个不存在的专用目录。

```sh
python3 tests/make_drag_source.py "$TEST_ROOT/drag-provider"
cd "$TEST_ROOT/drag-provider"
ohpm install --all
hvigorw --mode module -p module=entry@default -p product=default -p buildMode=debug assembleHap --no-daemon
```

将测试端与工作台分别安装在同一台 PC 模拟器，启动 `io.github.dshwithdsh.mwbdragtest` 的 EntryAbility，看到“已就绪”后拖动。应用侧使用 [ArkUI 拖放事件](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/arkts-common-events-drag-event/)及 [FileUri](https://developer.huawei.com/consumer/cn/doc/harmonyos-references/js-apis-data-uniformdatastruct/)。
