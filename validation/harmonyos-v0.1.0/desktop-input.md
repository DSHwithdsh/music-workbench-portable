# 跨应用拖入和文件多选

2026-12-19，官方 HarmonyOS PC 2in1 API 26 模拟器，未签名调试构建。所有输入均为合成数据。

1. 用“添加文件”在系统选择器进入测试目录，选中一项，Ctrl+A 后打开。目录含两首 M4A、一首 MP3 和两张封面图片，工作台收到 3 首音频。单选文件和“扫描文件夹”分别验收。
2. [独立发送端](../../harmonyos/tests/make_drag_source.py)复制测试工程配置，移除签名和权限，生成单独包名的 ArkUI 应用，将 3 秒 WAV 写入其沙箱。发送端与工作台使用两个独立的进程和窗口。测试应用不进入工作台 HAP。
3. 通过模拟器输入工具从发送端的“拖放样本 #1.wav”执行鼠标左键拖动至工作台内容区。初测读取 0 首。UDMF 的记录主类型为 `general.audio`，条目另含 `general.file-uri`。接收端改为逐条检查 `getTypes()` 并取 `FileUri.oriUri`，路径无法直接查询时继续使用授权的 URI。对非本地地址不发起网络请求。
4. 修正后导入 1 首，AVPlayer 进度经过 1384 ms 并正常结束。用系统选择器授权的目录输出 FLAC，大小 82,267 字节。用独立 FFmpeg 分别解码发送端的原始 WAV 和从模拟器回读的 FLAC，交错 s16le 的 SHA-256 均为 `097d8b1d50c01ffebd9cafa865fe41ff58b49b6477be8ba7490e5c1a54816058`。加入明确的复制语义后重建、重装、拖入复测仍通过。
5. 此为首轮记录。以下复测增加了桌面文件、目录、多条记录和输入框。单独文件管理器窗口、发送方退出后的授权寿命、真机外接存储仍待验。

## 复现

在配置好 SDK、Node、ohpm、Hvigor 的宿主执行，参数为一个不存在的专用目录。

```sh
python3 tests/make_drag_source.py "$TEST_ROOT/drag-provider"
cd "$TEST_ROOT/drag-provider"
ohpm install --all
hvigorw --mode module -p module=entry@default -p product=default -p buildMode=debug assembleHap --no-daemon
```

将测试端与工作台分别安装在同一台 PC 模拟器，启动 `io.github.dshwithdsh.mwbdragtest` 的 EntryAbility，看到“已就绪”后拖动。应用侧使用 [ArkUI 拖放事件](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/arkts-common-events-drag-event/)及 [FileUri](https://developer.huawei.com/consumer/cn/doc/harmonyos-references/js-apis-data-uniformdatastruct/)。

## 标签匹配、分轨和转码复测

同一台 26.0.0.107 2in1 模拟器，全程在两个独立窗口间以鼠标左键实际拖动。工作台调试构建的 SHA-256 前缀依次为 `f708bb18`、`aa36ea87`、`47aa7991`、`b8f6aca1`。最后一版修复了列表复用问题。校验文件来自上述测试的导出目录，最终候选包的单独复测见索引。

| 入口与输入 | 观察 | 截图 |
| --- | --- | --- |
| 标签页，独立发送端拖 WAV + LRC + PNG 至艺术家输入框 | 首轮返回 DRAG_FAILED。按[拖放事件文档](https://developer.huawei.com/consumer/cn/doc/harmonyos-references/ts-universal-events-drag-drop/)为搜索框、文本框与多行框显式转交文件，复测进入预览。采用后 5 项含歌名、艺术家、专辑、同步歌词、192 × 192 封面。未执行写入前原件不变 | [来源及建议](screenshots/drag-tags.png) |
| 两首 WAV、两个歌词文件和一张封面乱序拖入 | 本批下拉框逐首查看，秋日只显示自己的 TTML，另一首显示 LRC 和 PNG。切换文件前出现放弃确认，选继续编辑后修改和封面均保留 | [TTML](screenshots/drag-ttml.png) |
| 同一首歌附同名 LRC 和 TTML | 不默认选歌词，指定第二项才解析出 00:01.20。采纳后再拖 LRC 至歌词编辑区，提示保留编辑稿，返回仍为原 TTML 的内容 | [冲突](screenshots/drag-conflict.png) · [选定 TTML](screenshots/drag-choice.png) |
| 从模拟器桌面拖入有封面的合成 FLAC，再拖入 PNG | 提示已有封面并保留，不能用匹配覆盖。未申请额外系统文件权限 | [保留封面](screenshots/drag-preserve.png) |
| 桌面目录 MWB-Drag 拖至标签页与转码页 | 选择仅本次，授权目录内识别 2 首和同名 LRC。含两位艺术家的“潮汐”保留了已有歌词。默认库仍为 MWB-Audio，输出仍为 MWB-Guard。转码页显示两首，当前 FLAC 预设跳过相同规格的一首 | [默认位置](screenshots/drag-folder.png) · [目录转码](screenshots/drag-folder-transcode.png) |
| 转码页独立发送端一次拖两首 WAV | 保留 FLAC 预设，未点击开始时无新任务。仅勾选本批 2 首，显示全部后选中 2 / 7。发现虚拟列表曾沿用旧标题，修复为读取每次重绑定的 RepeatItem，复测标题、勾选与试听目标均正确 | [本次拖入](screenshots/drag-transcode.png) |
| 整轨与 CUE 一起拖入，或对选中的整轨单拖 CUE | 两种方式均得到两轨预览，用户确认后分轨。另拖引用上级路径的 CUE，提示不匹配，未执行读取或写入该路径 | [分轨预览](screenshots/drag-cue.png) |

写入副本后 WAV 为 532,384 字节，回读标题、艺术家、专辑、歌词及原图字节通过。两份 FLAC 大小为 82,267 和 169,113 字节。独立 FFmpeg 解码的 s16le 数据逐字节等于对应的原始输入。分轨分别为 66,444、65,856 帧，拼接与 132,300 帧原件一致。第二首为 240,000 帧，PCM SHA-256 为 `fff3c2e1343a8398c0bce2cf5f7198516795921e8a59e363d616034855eb6483`。

将合成测试的五份输出拷回独立空目录，保留导出名，在 harmonyos 下执行校验。勿传入私人曲库。

```sh
python3 tests/check_drag_exports.py "$TEST_ROOT/drag-provider" "$EXPORTS" \
  --core-test "$MWB_TEST_ROOT/native/core_test" --ffmpeg "$MWB_TEST_FFMPEG"
```

本地匹配仅在用户所选音频及其明示授权的附件中工作。优先同目录同文件名，跨目录要求唯一，冲突需手选，读取不全时放弃自动关联。用户主动单拖一个不同名附件可指定当前曲目并先行核对。建议值可来自 LRC 头、文件名及本地库中歌名和艺人一致、专辑不冲突、时长相差不超过 3 秒的唯一版本。不会替换已有值、手工编辑、多值标签或已有封面。批次内逐首审阅和另存，不代表已实现在线匹配、无人值守批量改签或原位写入。
