# macOS 0.3.4 发布复验

从交接提交 `8d95f8a` 继续。仅更改 macOS 代码、构建工作流和文档。Windows 保持 0.3.3。正式发布须单独确认。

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

## 对外发布注意事项

Windows 与 Mac 0.3.3 客户端都查询同一仓库的 latest。Windows 根据标签判断更新，不过滤 Mac 专属资产。若将 Mac 单平台正式版设为 latest，旧 Windows 用户也会收到更新提示。建议保留 v0.3.3 为 latest，Mac 0.3.4 以普通正式版本单独发布，通过版本页下载；这样现有 0.3.3 Mac 自动检查也不会提示 0.3.4。未修改 Windows 文件。
