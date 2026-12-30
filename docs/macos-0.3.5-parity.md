# Mac 0.3.5 同步与交接

共同基线为 `main@7587ffb`。对照 Windows 修复 `a6cfc48`、交接与发行源码 `4861272` 以及后续验证记录 `e0d27da`，在 `dev/macos-0.3.5` 单独修改 Mac 实现。两端仍分别打包各自源码。参见[面向用户的更新日志](../CHANGELOG-v0.3.5.md)和[真机记录](macos-0.3.5-validation.md)。

## 逐项对照

| 模块 | 这次在 Mac 上的处理 | 已有能力与平台差异 |
|---|---|---|
| music_tags | 清空时只移除正在显示的无描述 USLT 或 COMM，重读核对其他帧。恢复前复查目标、关联收据的绝对源路径和备份，复制后再验摘要。提交和回滚时复查父目录链接。 | 保留描述帧、iTunSMPB、多值、非正面封面、自动补空、原始 PCM 与格式核对。继续支持同一文件在不同卷上的 Unicode 拼写差异。 |
| music_organizer | 沿用 Mac 代码，复测预览后修改、音频及歌词同名、目录链接、跨卷复制和逆序回滚。 | Mac 已对粗粒度时间戳加内容摘要。APFS 与 exFAT 使用本地排他移动及安全复制回退。Windows 目录联接另由 Windows 处理。 |
| music_core | 成品或校验记录是链接、仅剩校验记录时拒写。排他发布校验文件，失败只回收身份和摘要仍一致的本次成品。历史查重跳过缺字段、相对路径、隐藏目录、链接和非音频路径。 | 已有静默进程超时、停止状态、已完成结果保留和旧版单声道 AAC 限制。旧 128 kb/s 每声道记录只有双声道才能复用为 256 kb/s。 |
| music_app | 日志不可写时向界面报告，工作线程清理出错也要提交任务结果。 | 保留下载准备取消、等待端口超时和会话所有权判断。只在明确下载或准备环境时使用服务。 |
| freac_engine | CUE 自动选择排除符号链接。按 CoreAudio 和 FDK 各自的每声道上限选编码路径。超出 AAC-LC 帧容量时提前提示。 | 已过滤隐藏文件、支持反斜杠相对路径。保留 CoreAudio、FDK、FFmpeg、Hi-Res、响度及分轨。 |
| music_library、music_catalog、music_matching | 复核后保留现状。 | 匹配模块两端内容相同。目录解析及异常处理一致，封面转换的进程环境不同。保留 Mac 早停、隐藏过滤、afplay 与解码回退。 |
| app_updater、release_notice | 分页选 Mac 正式版，核对 DMG 与校验文件地址，筛选远端日志的版本及平台。构建时同一 Mac 节同时进入应用和 DMG。 | 保留首次显示、静音、手动查看、离线运行及只打开本仓库发布页。Windows 有自己的安装包组合。 |
| Mac 构建与验收 | 版本 0.3.5，构建号 305.1。候选依赖锁定统一版 304.2。构建时按文件身份识别临时路径，对仍在挂载的测试卷限时重试卸载。 | 不改原生窗口、AppKit、Docker Desktop、凭据辅助程序及用户数据位置。没有引入 WSL、注册表、WinMM、EXE 或 Windows 凭据依赖。 |

本次在修复前用合成数据复现了清空主歌词误删翻译、残缺报告触发 KeyError、已有孤立收据被覆盖和清理时日志写入错误阻断完成事件。对应回归位于 Mac 的 test_music_tags、test_pipeline 和 test_ui_ctrl034。新增检查也覆盖进程超时、CUE 链接、备份关系、AAC 旧收据和跨页错峰更新。

## 0.3.4 升级与后续合并

在基线两份 app_updater 上模拟三条正式 Release，两个 0.3.5 独立标签都具备各自附件。发布后用真实发行列表再次回放，结果与下表中 %2B 编码的情形一致。表内为 0.3.4 客户端执行检查的结果。

| 全局 Latest | Windows 0.3.4 | Mac 0.3.4 |
|---|---|---|
| v0.3.4 | 无提示 | 无提示 |
| v0.3.5+macos | 误指向 Mac 页 | 下载地址使用 %2B 时找到新版，裸加号时漏报 |
| v0.3.5+windows | 指向 Windows 页 | 回查列表，地址使用 %2B 时找到 Mac 包，裸加号时漏报 |

1. 本次两个平台从各自分支发布。主线合并仍待确认。建议先合 Windows，再将最新 main 合入 Mac 分支，按下文处理更新日志，复跑双方回归后合 Mac。下一版两端同步同一主线基线，各自验包。
2. 保留 v0.3.4 为全局 Latest，旧客户端需首次手动升级。使用 [Mac 独立发行页](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.3.5%2Bmacos)和 [Windows 独立发行页](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.3.5%2Bwindows)。主线合并时建议在 README 补充两个平台的入口。
3. 只有双端均就绪且实测 API 以 %2B 返回 Mac 下载链接、两端旧客户端均能正确升级后，才考虑经负责人批准将 Windows 版作为过渡 Latest。否则继续手动引导。0.3.5 Mac 不依赖该标记，按稳定版本排序，统一标签只接受到 v0.3.4。校验文件存在性及地址检查与安装包字节验哈希是两项不同检查。
4. Windows 端请复核旧客户端过渡和仅取前 100 条时的错峰行为，协商统一正式标签、预发布及缺少 SHA-256 的处理。Mac 要求 `vX.Y.Z+macos`、`MusicWorkbench-X.Y.Z-arm64.dmg` 和附加 `.sha256` 的同名文件。双方各自在发行前确认发布工具识别独立附件集合。本次仅负责 Mac 发布，未操作 Windows 分支或附件。

## 合并预检与 Windows 跟进

在 Mac 修复提交与 Windows 4861272、e0d27da 上分别执行 `git merge-tree --write-tree`，只有 `CHANGELOG-v0.3.5.md` 同名新增冲突，无源码冲突。已按字节核对 Mac 文件以 Windows 文件全文开头。若合并时 Windows 节未变，可直接选取 Mac 分支的双节文件。若 Windows 又有修改，先保留最新 Windows 节再接入 Mac 节。两个平台分别复验打包后只显示本端。

建议 Windows 复测 48 kHz 单声道 AAC 320k。Mac 发现 FFmpeg 会将每帧 6826.67 位的请求降至 6144 位，错误级别日志看不到警告。Mac 在复用收据和编码前检查该组合，提示更改采样率或码率。Windows 的 FDK 路径无需引入 CoreAudio 判断。

## 共享核心建议，待确认

先固定两端输入输出样例，从完全相同的 music_matching 开始，再提取目录解析和日志筛选。第二批考虑版本排序及平台附件策略、CUE 解析、标签选择和收据判断。让路径规则、文件提交、服务、播放器、窗口和进程管理留在各自平台。每次抽取都要同时验证两套源码及冻结包的导入、旧设置和收据兼容，文件写入另测 NTFS、APFS 和 exFAT。本次不新增 core/ 或改变公开接口与双端构建布局。
