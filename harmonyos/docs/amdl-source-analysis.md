# AMDL 源码核查与复用结果

2026-12-19 · HarmonyOS PC 0.1.0 开发分支

## 结论

交互和任务规则先对照 [Windows 正式版](https://github.com/DSHwithdsh/music-workbench-portable/tree/95dc59f41551221fd5b7d5ae0a5c0f763698c027/src)。追踪 Go 来源、ARM64 构建和成品数据时对照 [macOS 正式版](https://github.com/DSHwithdsh/music-workbench-portable/tree/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3)。两个平台都通过本地程序和独立服务工作，没有可直接让 HAP 调用的统一 HTTPS 下载接口。

本次验证了上游 33 个 Go 文件中的 **10 个实现或声明文件和 1 个测试文件**。其中包括 5 个独立标签库文件。按完整子包计，验证了 `utils/bridgeio`、`utils/structs`、`go-mp4tag`，另验证 3 个单独文件。复用范围限于进度、数据结构、标签读取和成品事件。不能据此推算下载引擎完成度。

发布候选代码中没有复制这些上游 Go 文件。新服务独立实现了读取成品记录、读取曲目清单、搜索以及文件交付。实验程序只在开发盘的隔离目录中从固定档案生成。**目前没有完成 Apple Music 账户登录、Wrapper 部署或从 Apple 获取整首音频的实测。**

## 固定输入

### 2026-12-26 的 openEuler 移植试验

这次从同一份 Mac 固定源码包中选取 4 个实现或声明文件和 1 个上游测试，均在上次核对的 11 个文件之内。原版进度、曲目模型和成品序列化已接到独立的 HTTPS 文件接收程序。代码位于[离线构建脚本](../tests/build_legacy_fetch.py)和[事件适配](../tests/legacy_fetch.go.in)。合成数据不再写死在事件适配器中。收到的字节驱动真实进度，只在文件和清单整体保存后才输出成品事件。文件没有 Apple 编号时只保存文件和清单。

Mac 的 [0.4.1 构建记录](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/BUILD-PROVENANCE.json)给出 macOS ARM64 成品的来源和摘要。[第三方来源表](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/licenses/SOURCES.txt)中的 Wrapper 指向独立 Linux ARM64 制品来源。下载器的 Go 提交无法证明 Wrapper 的源码版本。原服务涉及受保护音频处理，未移植、运行或打包。实验没有编译完整上游主程序。

开发包仍然只包含自有 Go 服务。可直接运行的 `--fetch-to` 和 `--lookup-apple` 共用这次验证的取歌与校验实现。常规构建使用终端进度和带 SHA-256 的清单。单独的上游兼容性构建留在测试盘。两者的 Mac 宿主、openEuler、鸿蒙 6 与 7 运行结果分别见[专项验收](../../validation/harmonyos-v0.1.0/openeuler-fetch.md)。

### 上次清点使用的原始制品

| 核查对象 | 证据和边界 |
| --- | --- |
| macOS | [prepare_assets.py](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/prepare_assets.py) 固定仓库版本和目录。[构建来源](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/BUILD-PROVENANCE.json)与[来源表](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/licenses/SOURCES.txt)记录制品。[正式构建输入恢复](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/restore_release_inputs.py)还会取回固定摘要的既有文件 |
| Windows | [THIRD-PARTY.md](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/THIRD-PARTY.md)记录已有 downloader.exe。没有证据证明它和 Mac 固定快照逐字节或逐功能一致 |
| 上游 | [rwnk-12/apmyx-gui · backend/providers/legacy](https://github.com/rwnk-12/apmyx-gui/tree/5e17b686ca4a01b0c0397f28061788b7c36d07d5/backend/providers/legacy)。本次取得的固定 ZIP 经 SHA-256 核对为 `6770339006732ff00189e55216c1c3dec6d9d999676d4b83595e71f4b128fde8`。这是源码档案的摘要 |
| 依赖 | [go.mod](https://github.com/rwnk-12/apmyx-gui/blob/5e17b686ca4a01b0c0397f28061788b7c36d07d5/backend/providers/legacy/go.mod) 声明 Go 1.23.1、内嵌 go-mp4tag 替换、播放列表、终端进度、XML 和序列化等依赖。`service/go.mod` 单独使用 Go 1.24+ 标准库，未导入上游完整依赖树 |

## 文件清点

下表逐项合计 33 个，含两个测试文件，源档案中所有这些目录均相对 `backend/providers/legacy`。未在 HAP 内执行 Linux 程序。

| 位置 | Go 文件 | 验证与取舍 |
| --- | ---: | --- |
| 根目录 | 3 | main.go 集成命令行参数、配置、交互、路径、外部工具和任务处理。单独编译 bridge_metadata.go 的事件序列化，替换测试写入目标。没有编译主程序或原 bridge_test.go |
| go-mp4tag | 5 | 独立 MIT 子模块，5 个文件一起编译，实际读取合成 ALAC 的标题、艺术家和专辑。写入仍复用鸿蒙 TagLib 核心 |
| utils/ampapi | 9 | 单独验证 track.go 的 TrackRespData。其余目录查询、账户和网络上下文需要独立审查。HAP 通过公开目录查询，不移植其中的会话逻辑 |
| utils/bridgeio | 2 | 直接编译实现和原测试。已知、未知总量的进度边界通过 |
| utils/lyrics | 2 | raw.go 随事件代码编译。未接入在线歌词获取。原生侧仍可导入本地 LRC、TTML |
| utils/structs | 1 | 验证 Storefront 字段。没有读取用户配置或复用凭据 |
| utils/task | 4 | 模型和终端操作耦合，保留歌曲编号和顺序的含义。以 ArkTS 队列、Go 服务查询重写 |
| utils/runv2、utils/runv3 及其子目录 | 7 | 受保护媒体处理不在本次复用和分发范围内。没有运行这些路径 |

[上游 main.go](https://github.com/rwnk-12/apmyx-gui/blob/5e17b686ca4a01b0c0397f28061788b7c36d07d5/backend/providers/legacy/main.go) 的 242 行读取程序旁的配置，835、900 行一带操作保存目录，972、1317 行可调用本机媒体工具，1132、1392 行一带构造清单，1819 行附近接入成品事件，2394 行是 CLI 入口。Go 交叉编译成功只说明目标二进制可以生成。文件授权、外部工具、服务环境、会话和内容来源需要单独验证。

[bridge_metadata.go](https://github.com/rwnk-12/apmyx-gui/blob/5e17b686ca4a01b0c0397f28061788b7c36d07d5/backend/providers/legacy/bridge_metadata.go) 输出目录 JSON、进度、总结和成品事件。`AMDL_ARTIFACT::` 后的第 1 版 JSON 包含路径、歌曲、专辑、歌单和序号等。新服务只从用户明确指定的目录读取已完成文件，忽略其中的歌词正文、封面数据和其他私有字段。进度事件单独出现不算下载完成。不能假设正式版每次都会留存这种事件文件。

## 业务规则对照

| Windows 0.4.1 入口 | 鸿蒙行为与差异 |
| --- | --- |
| [apple_music_ui.py · collection_tracks / resolve_download_items](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/src/apple_music_ui.py#L81-L168) | 先查 Apple 目录，点击专辑可展开。链接查询保留整张专辑的 ID，独立服务可以读取 `albumData` 和 `tracks[].trackData` 补齐已知文件的归属。只选有文件的歌曲，支持局部专辑，按曲目排队。服务没有文件的部分不会凭公开目录创建空任务 |
| [music_core.py · parse_links / download_item](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/src/music_core.py#L296-L334) | 保留分享链接、Markdown、多行、地区、单曲参数及去重规则。鸿蒙按地区、类型和编号去重，额外支持服务内的艺人查询。桌面两端解析函数对 33 个共同输入分别生成预期值 |
| [find_library_duplicates / Pipeline.prepare_downloads](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/src/music_core.py#L337-L368) | Windows 支持按编号、归一化艺人和歌名、完整曲序查找候选。鸿蒙按单曲检查选定输出树中的同长度文件，编号、艺人和标题用于排序，以原件或近期成品摘要回读核实。没有仅读文件名就跳过，也没有实现跨任意库的同一性推断 |
| [parse_download_line / failed_download_urls](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/src/music_core.py#L369-L448) | 服务以结构化任务状态和实际接收字节驱动 UI。仅重试失败曲目，回执失败重核成品。与旧 CLI 文本解析保持接口隔离 |
| [Pipeline.after_download](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/src/music_core.py#L1050) | 一次收取后可生成多种输出，原文件按字节保留。转码只补缺失的标签，保留多值和封面。成品可加入音乐库再归档。未自动联网补词、自动上传或接入服务器助手 |

[Mac 核心](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/src/music_core.py)和[服务层](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/src/mac_service.py)提供了实现参考。Windows 使用 WSL、Mac 使用 Docker 的部署逻辑不带入原生工程。两端 Python [35 个共用函数的隔离测试](../../validation/harmonyos-v0.1.0/reuse.md)仍保留，不要求用户在 HAP 安装 Python。

## 核验与分发

[check_legacy.py](../tests/check_legacy.py) 校验完整 ZIP 后只复制上述固定清单到一个新目录，测试实际的上游进度、MP4 读取和事件输出，再让 [interop_test.go](../service/interop_test.go) 以四类编号查询合成 ALAC。macOS ARM64 和独立 openEuler ARM64 均通过。原始测试文件和生成的临时程序不进入开发包。

上游[根许可证](https://github.com/rwnk-12/apmyx-gui/blob/5e17b686ca4a01b0c0397f28061788b7c36d07d5/LICENSE)为 GPL 第 3 版，[内嵌标签库](https://github.com/rwnk-12/apmyx-gui/blob/5e17b686ca4a01b0c0397f28061788b7c36d07d5/backend/providers/legacy/go-mp4tag/LICENSE)另含 MIT 声明。若将来分发上游代码或二进制，逐项核对许可证、修改说明、对应源码及构建材料，参照 [GPLv3 第 4 至 6 节](https://www.gnu.org/licenses/gpl-3.0.en.html)。本次仅交付自有服务及鸿蒙工程。内容来源的导出许可需另行核对，开源代码许可不能代替音乐授权。

[端到端架构](amdl-architecture.md) · [新接口](task-api.md) · [验收矩阵](../../validation/harmonyos-v0.1.0/amdl.md)


## 归档完成后接续旧任务

Windows 0.4.1 的 `src/music_core.py` 第 976、1104 行与 macOS 0.4.1 的 `macos-v0.3/src/music_core.py` 第 1078、1207 行把归档后的成品路径及 SHA-256 写入 `downloads[].verified`。制作报告时的单曲链接可以给成品提供歌曲编号。专辑或歌单链接只能给出集合，逐曲编号仍须取自文件标签或另行提供的曲目表。只有文件夹的“已跳过”不能直接恢复。

鸿蒙独立服务现可[读取任务报告](../service/README.md)，无需移交原桌面程序、会话或下载器。报告的路径经原输出目录映射后，服务仅在用户指定的目录内打开文件，校验通过后才能建立可下载索引。[跨平台复测结果](../../validation/harmonyos-v0.1.0/amdl-reports.md)。
