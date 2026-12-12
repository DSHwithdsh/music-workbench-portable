# macOS 0.3.4 发布复验

从交接提交 `8d95f8a` 继续。本记录适用于 macOS。本次先发布 Mac，Windows 后续单独复验。

## 复现与修复

- [macOS 15 首次构建](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/48983220976) 在编译时无法识别 `NSGlassEffectView`。提交 `f150b19` 按运行系统动态查找该类，保留较早系统的 `NSVisualEffectView`。同时已统一工作流版本 0.3.4、构建号 304.1 和产物名称。
- [macOS 27 初测](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/48983223680) 的 278 项源码测试有 4 项失败。[macOS 15 修复编译后](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/48983442921) 有 3 项失败，未进入 Liquid Glass 编辑器检查。Python 3.14 非严格路径解析允许循环链接留在结果中，导致错误读取历史。提交 `711545b` 在读历史前严格解析并核对目录，加入缺失路径和普通文件回归。
- 同一提交修正三处验收偏差。发现页按明确的两个选中链接检查下载调用；服务等待按顺序检查下载阶段和登录提示；关闭窗口时用真实 Pipeline 验证停止及中断标记，继续断言不查重、不探测服务、不启动下载。

## 媒体复验

在 macOS 27.2.1 arm64 使用交接 ZIP `6eb742f5…` 的 FFmpeg，禁止其他子进程和 Python 网络连接。重新组合 42 项，含 TagTests 20 项、LibraryTests 6 项、OrganizerTests 13 项及 LocalWorkflowTests 的自动补全与编辑冲突 3 项。没有原始 42 项清单，以下是本轮可复现的结果。

|用例|仅允许 FFmpeg|正常编码路径|
|---|---|---|
|`test_accented_and_voiced_filename_receipt_restore_and_resume_from_rescan`|FLAC 编码被拦截 1 次|15、27 均通过|
|`test_receipts_follow_tag_only_changes_and_resume`|FLAC、AAC 编码被拦截 2 次|15、27 均通过|

本地受限运行 40/42，三次拦截的可执行文件均为 `freaccmd`。按完整用例名逐项核对上述两轮 Actions 源码日志，正常路径均为 42/42，另外 NativeCodecTests 9/9，覆盖内置预设、采样率、位深、DSP、CUE、元数据及重复跳过。不需修改编码器。LibraryTests 的播放替身无法验证实际音频输出。

## 交接包复核

本机未开窗、未播放、未实装。源码离线 140/140、交接 ZIP 冻结离线 140/140、验收工具回归 24/24、原生排序与拖拽 10 项及发现页焦点 11 项通过。PKG `feea4749…` 独立静态复验通过。0.3.3 正式 DMG `83c2abad…` 与 0.3.4 交接 DMG `decf2ad3…` 复算相符。源码修复后另跑 140 项全部通过。交接包的结果不计入新构建。

## 711545b 的原生预览

[独立图形预览](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/48983882692)在 macOS 27.0.1 arm64 使用 NSGlassEffectView。六页、进度表头委托排序、1040 × 700 窄窗任务栏、下载环境对话框和正常关闭通过，无回调异常，无服务操作。[报告](preview-711545b/preview.json)中 13 个不同截图文件的摘要全部复算相符。目视抽查[浅色队列](preview-711545b/preview-queue-light.png)、[深色队列](preview-711545b/preview-queue-dark.png)和[紧凑发现页](preview-711545b/preview-compact.png)。未在用户桌面执行手动鼠标、Finder 拖放、中文输入法或 VoiceOver 验收。

## b7c1ada 发行构建

[Actions 48984921040](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/48984921040)，提交 `b7c1ada72627a4c8d5e0d8da34adceec60cfde19`，版本 0.3.4 (304.1)。本地下载后复算 `MusicWorkbench-0.3.4-arm64.dmg` 的 SHA-256 为 `a95c1e0634090f78d1437feafd9bc28b4b1c1a56fd428a393147b634f3d3634b`，与构建产物和两份安装报告一致。

上轮 [711545b 安装检查](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/48983880417) 发现旧 lipo 解析参数顺序不同，现已统一为先传文件再传架构。旧 SDK 构建的 NSButton 两侧在截图中可见高对比度外边框，原校验将左边框判为图标。已排除横跨至少半个按钮高度的双侧连续边缘，保留边距、对齐和间距断言。复算失败截图得到主按钮左右各 19 点、图文间距 5 点。新增 1×、2× 及重叠反例，验收工具共 26 项通过。

|检查|结果|
|---|---|
|macOS 15.8.3 原生 ARM|[源码](b7c1ada/build/source-tests.json)与[冻结](b7c1ada/build/frozen-self-test.json)各 278/278，零跳过。[只读 DMG](b7c1ada/build/mounted-gui.json) 和[冻结界面](b7c1ada/build/frozen-gui-smoke.json)均使用 NSVisualEffectView，无回调异常。|
|macOS 15.8.3 全新安装|[收据](b7c1ada/clean/receipt.json)、签名、arm64、1038 个条目一致。[六页 GUI](b7c1ada/clean/gui-smoke.json) 使用 NSVisualEffectView，正常关闭。|
|macOS 27.0.1 与 0.3.3 共存|[收据](b7c1ada/coexist/receipt.json)、签名、arm64、1038 个条目一致。正式版 Info.plist、运行镜像和默认目录的合成 settings.json 在[安装前](b7c1ada/coexist/before.txt)与[安装后](b7c1ada/coexist/after.txt)摘要完全相同。[六页 GUI](b7c1ada/coexist/gui-smoke.json)使用 NSGlassEffectView，排序委托、窄窗进度和关闭通过。抽查[浅色](b7c1ada/coexist/gui-smoke-queue-light.png)与[深色](b7c1ada/coexist/gui-smoke-queue-dark.png)任务截图。|
|系统播放器|[15](b7c1ada/clean/playback.json) 与 [27](b7c1ada/coexist/playback.json) 均通过真实 afplay 播放合成 WAV 和 FFmpeg 解码后的 Opus，验证进程、暂停、恢复、结束和清理。没有人工听音。|

两个临时系统从同一个 DMG 提取内层应用，生成相同 ZIP `7349372b…`，分别制作并安装未签名的测试 PKG。静态清单和实际安装收据分开保存。候选使用独立安装路径，启动时使用隔离状态。共存验证不包括两个版本同时写同一配置，也不代表原位升级、开发者签名或公证。正式附件仅准备 DMG 和对应 SHA-256 文件。

以 `ae97f3d` 的两端更新器模拟 latest 分别为 0.3.3 和 0.3.4，前者均返回已是最新，后者均提示更新。旧版 Windows 不检查附件平台。Mac 单独发布时保留 0.3.3 为 Latest，Mac 用户通过发布页下载。旧版手柄连接后切走前台的问题见 [#2](https://github.com/DSHwithdsh/music-workbench-portable/issues/2)，未在 0.3.4 复现或宣称修复。

[macOS 27 磁盘组合](b7c1ada/storage/storage-matrix.json)全部通过。应用和音乐库分别放在 APFS 与挂载的 exFAT 测试卷，四种组合各 278 项、零跳过。[正常退出](b7c1ada/storage/launcher-exit.json)确认主程序、监控进程和内层镜像释放。[Docker 安装](b7c1ada/storage/docker-install.json)及凭据助手通过，临时机引擎未就绪，未部署实际下载服务。[独立 Linux ARM 离线服务测试](b7c1ada/storage/service-startup.json)使用合成输入通过。未使用真实账号登录或下载。
