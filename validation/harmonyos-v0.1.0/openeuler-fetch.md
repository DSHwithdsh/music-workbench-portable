# openEuler 上的 Go 取歌和鸿蒙 PC 交付

2026-12-26 UTC · 0.1.0 开发分支 · [机器可读记录与 SHA-256](openeuler-fetch.json)

**未取得 Apple Music 整曲文件。** 真实联网验证了 Apple 目录查询，也验证了从另一个明确提供文件的来源下载完整音频。用于下载、解码和截图的音乐全部为项目合成曲。没有登录 Apple 账号、迁移会话、运行 Wrapper 或编译完整上游主程序。

## 这次真正运行的程序

| 程序 | 输入与作用 | 验收 |
| --- | --- | --- |
| 独立 Go 程序 | Go 1.27.5，标准库，关闭 CGO。以 Apple 链接在指定来源选歌，可选公开目录核对。按段接收、落盘、回读校验并生成 `catalog.json` | macOS ARM64 竞态检测 30 项，openEuler ARM64 30 项，均通过 |
| 兼容性实验 | 核对 macOS 0.4.1 固定的归档。只链接原版 `bridge_metadata.go`、`utils/bridgeio/progress.go`、`utils/ampapi/track.go`、`utils/lyrics/raw.go`。同一个独立接收器将字节数和已完成的文件交给这些组件 | openEuler 通过相同 30 项和 1 项原版进度测试。读取 39 条真实进度、1 条成品和 1 条摘要。原文件和事件可由独立程序重新索引。仅留在开发测试环境 |
| 鸿蒙主程序 | 延用 [5b98c49 开发包](desktop-service.md)的 release 主 HAP。新功能在 Go 程序和启动脚本内。两台模拟器使用 HDC 反向端口转发到独立 openEuler | 连接、检索、收取整曲、三种输出、回读及断开均通过。未接入华为 PC 真机或设备自带融合开发引擎 |

[源码范围与固定版本](../../harmonyos/docs/amdl-source-analysis.md)列出前一轮 11 个文件的核查结果。本轮选用其中 5 个，数量不能累加。原有传输服务与 Wrapper 也要分开看。可用程序只处理明确提供的普通文件。

## 真实 Apple 查询和独立音源

使用 RC20 上的 macOS 27.2.1 ARM64 开发机。Apple Virtualization 启动一次性 openEuler 24.03 LTS-SP3，内核 `6.6.0-132.0.0.111.oe2403sp3.aarch64`，用户 UID 1000。联网轮次使用 NAT，不挂载宿主机目录或数据盘。其余 Linux 验证关闭虚拟网卡。

1. 查询美国区 [Nocturne](https://music.apple.com/us/song/id/531446365)。宿主独立程序和 openEuler 兼容性程序都得到了歌曲编号 `531446365`、艺人 Classical Piano Music Masters 和 219429 毫秒。用该曲筛选只含《落日回旋》的清单，提示来源没有匹配项，未建立输出目录。
2. 单独选择[项目自制的 FLAC](https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/3859ba67e141c691a24a939607727261cb4199fc/validation/harmonyos-v0.1.0/http-source/full.json)。通过 HTTPS 从 GitHub 收到 2193776 字节，192 秒，SHA-256 与原始夹具一致。它没有 Apple 编号，兼容性程序只生成清单，没有编造 Apple 事件。
3. [Apple 公开查询文档](https://developer.apple.com/library/archive/documentation/AudioVideo/Conceptual/iTuneSearchAPI/LookupExamples.html)提供按编号查目录的例子。[MusicKit](https://developer.apple.com/musickit/)说明目录、资料库和播放能力。在这些文档中没有找到让工作台从订阅曲库导出普通整曲音频文件的公开接口。已购买的可独立复制的音乐文件可用[现有目录模式](../../harmonyos/service/README.md)，例如 [iTunes Plus](https://support.apple.com/en-ie/guide/music/mus3e2346c2/1.7/mac/27)。

## 断网后交给鸿蒙

每次启动独立合成 HTTPS 来源。按合成编号选择《落日回旋》ALAC，44100 Hz、双声道、16 位、192 秒。以 256 KiB 请求 38 段，在偏移 4194304 模拟一次 HTTP 503。只重试这一段，从头开始的次数为 1。源文件 9830442 字节，落盘回读与原件相同。**随后终止测试音源进程**。由标准服务使用本地清单和成品接续工作。只检查清单、按编号选歌、接收文件、解码与保存是不同的验证步骤。

| 系统与取歌流程 | 配对及窗口 | 原件 ALAC | FLAC | AAC |
| --- | --- | ---: | ---: | ---: |
| [鸿蒙 6 · API 20](screenshots/oe-fetch20.png)，独立启动器 | 从公开连接文本还原 JSON，选择文件、检查连接、核对指纹并配对 | 9830442 字节 | 7874466 字节 | 6281399 字节 |
| [鸿蒙 7 · API 26](screenshots/oe-fetch26.png)，兼容性实验 | 粘贴公开连接文本、核对指纹并配对 | 9830442 字节 | 7874466 字节 | 6279603 字节 |

- 两端原件逐字节一致。FLAC 解码后与原始 WAV 的 8467200 帧 PCM 一致。用 FFmpeg 8.1.4 与 FFprobe 读取全部产物，AAC 各有 8270 个音频包，时间轴 8467200 帧。解码原始尾部各有 256 帧填充，按时间轴检查。各自 SHA-256 与同系统上一次[独立验收](desktop-service.json)相符。
- 两个 AAC 文件大小相差 1796 字节。分别解码到双声道有符号 16 位小端 PCM，取前 8467200 帧逐样本比较。16934400 个采样值中有 189250 个不同，最大绝对差 48，均方根差约 0.219。首尾时间和信号检查均通过。未做音质听评。
- API 20 自动输入长文本时，过早发起的两次输入均未进入文本框。配对改用文件并完成。服务退出后等焦点就绪，再次将同一公开文本输入控件，913 个字符完全相同。没有据此声称重复完成了文本配对。
- API 26 首次无窗口启动未成功进入可测试状态，按常规方式重新启动并等待桌面加载后完成实测。断开后两次服务均正常结束，临时 HDC 转发均已移除。API 20 正常关窗。API 26 关窗自动化超时，随后停止模拟器，本轮未确认其应用窗口的常规退出。
- macOS 从 HDC 向 RC20 的 exFAT 分区接收文件时自动产生 AppleDouble 伴随文件。验收脚本只跳过存在对应原件且带正确文件头的伴随文件。以同一份 API 26 输出复查，exFAT 与 APFS 结果一致。
- 断网、来源不允许、错误地区、不同编号、错误格式、短片段、摘要不符、中途取消、后续曲目失败、既有输出目录和子进程崩溃均有覆盖。30 秒音频按 192 秒申报会失败，按 30 秒可通过。仅凭文件头和来源自己给的摘要无法证明音乐身份。未验证跨进程续传、外置盘热拔插和真机保障。

## 复验入口

- [开发包命令](../../harmonyos/service/README.md)可在普通 Linux ARM64 账户分别复测在线目录、合成曲下载和断网配对。取歌命令没有后台监听。没有独立文件来源时，Apple 单曲链接只用于查资料。
- 在 `harmonyos/service` 执行 `go vet ./...` 和 `go test -race -count=1 ./...`。在隔离测试盘提供 `MWB_REPORT_TEST_DIR`、`MWB_INTEROP_DIR` 和 `MWB_TRACK_FIXTURES` 可一并运行可选用例。前两项使用[双端报告夹具](amdl-reports.md)与[上游兼容夹具](amdl.md)。
- 第三项目录中的 `original.m4a` 是[整曲夹具](full-track.md)中的《落日回旋》，`clip.m4a` 取自同一套 controls 的《短序》，`rondo.flac` 取本仓库合成曲。用 FFmpeg 从同一 `reference.wav` 以 `-c:a aac -b:a 192k` 生成 `aac.m4a`。用 [full_track.py](../../harmonyos/tests/full_track.py) 对取回的三份文件运行 `check`。
- [build_legacy_fetch.py](../../harmonyos/tests/build_legacy_fetch.py)只接受固定归档和新目录，离线构建元数据兼容实验。[test_legacy_fetch.py](../../harmonyos/tests/test_legacy_fetch.py)在独立 ARM64 Linux 以普通用户运行，依次指定实验程序、标准程序、[合成源](../../harmonyos/tests/https_origin.go)和固定测试 ALAC。[test_desktop_service.py](../../harmonyos/tests/test_desktop_service.py)使用解压的开发包、合成源和同一 ALAC 复测启动器。所有 CLI 日志、连接文件、测试凭据和虚拟磁盘留在本地。

## 开发包复验

在 [15a4ddc](https://github.com/DSHwithdsh/music-workbench-portable/commit/15a4ddc486561b0e7f8eee7ecf64e0c67721f4c1) 的干净工作树中运行 `tools/package_dev.py`。从该提交的源码归档编译 Go 工具。主工程、扩展和构建脚本与 `5b98c49` 无变化，沿用该次验收的 APP、HAP、HSP。包名 `MusicWorkbench-HarmonyOS-PC-AMDL-Dev-15a4ddc.zip`，79553895 字节。SHA-256 为 `c57a1dfc24343c0f8847a0eb0e154c98427b9bcc339e81e93220e494acaac3b7`。只在本地留存无签名开发包。

解压后重新核对 27 个文件。正式构建模式的 HAP、Linux 和 macOS 两个取歌程序与本轮测试程序逐字节相同。使用从 ZIP 取出的 Linux 程序、启动脚本、摘要表、样例和测试源码再次运行离线测试，服务子进程异常退出后的重启、取歌、不覆盖、离线二次交付和断开均通过。实验二进制和上游源码未混入开发包。

另以解压包中的启动器在 NAT 联网的 Linux 客户机查询美国区专辑 `531446218`，收到 19 条歌曲记录，包含 `531446365` 和 219429 毫秒。单曲与合成文件目录不匹配时未创建目标目录。单独下载公开测试 FLAC 并检查 SHA-256 通过。复查确认无取歌临时目录残留。Mac 工具在 RC20 的 exFAT 分区直接运行，查单曲、下载同一份合成文件、回读成品清单、FFprobe 验证 192 秒均通过。
