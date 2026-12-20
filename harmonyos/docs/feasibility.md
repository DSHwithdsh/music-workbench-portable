# HarmonyOS PC 可行性与架构决策

调研日期 2026-12-19。目标为 MateBook Pro、MateBook Fold 等运行原生 HarmonyOS 的电脑。平台文档说明可用接口，交叉编译说明目标文件可生成，模拟器和实体机器分别记录。某台设备能否访问某个目录、支持某种音频编码，最终都要在该设备上确认。

## 版本与开发机

- 华为[模块配置](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/module-configuration-file/)和[电脑适配指南](https://developer.huawei.com/consumer/cn/doc/best-practices/bpta-pc-guide/)将 PC/2in1 对应到 `deviceTypes: ["2in1"]`。仅声明该设备类型，使用 Stage、UIAbility、ArkUI 和系统自由窗口。适配选择见[自由窗口布局](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/application-adaptation-freeform-window/)。
- [26.0.1 概览](https://developer.huawei.com/consumer/cn/doc/harmonyos-releases/overview-2601/)将 26.0.1 列为用于新增特性的增量版。[26.0.0 配套表](https://developer.huawei.com/consumer/cn/doc/harmonyos-releases/deveco-studio-new-features-2600/)与当前实际安装相符。[升级指导](https://developer.huawei.com/consumer/cn/doc/doccenter-release-notes/upgrade-adaptation)给出 HarmonyOS 7.0 对应 API 26.0.0。使用现有 Release 工具，避免依赖增量版专有接口。
- macOS 27.2.1、Apple M4、16 GiB，已找到 DevEco Studio 26.0.0.865、SDK 26.0.0.105、Hvigor 6.26.9、ohpm 26.0.0.630、Node 24.14.1、JBR 25.0.2、CMake 3.28.2、SDK Clang 15.0.4 与 hdc 3.2.0f。可在本机使用配套命令行工具。构建、解压、测试及新增模拟器磁盘均放外置卷。exFAT 会生成 AppleDouble 并影响 Git 索引及符号链接，使用外置卷上的 APFS 稀疏映像构建。
- 目标 API 26.0.0，已在模拟器覆盖的兼容下限为 HarmonyOS 6.0.0（API 20），首个 ABI `arm64-v8a`。目标和下限已通过同一 SDK 编译。华为[模拟器 CLI](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/ide-emulator-command-line/)在本机列出了 6.0.0 至 7.0.0 的 2in1 镜像，MateBook Pro 的默认规格为 3120 × 2080、304 dpi。具体覆盖以[验收](../../validation/harmonyos-v0.1.0/README.md)为准。

## 依赖选择

| 项目 | 证据与结论 | 0.1.0 决策 |
| --- | --- | --- |
| Python | [官方开发语言](https://developer.huawei.com/consumer/cn/doc/guidebook/programming-language1-0000002593254720/)列出 ArkTS 与 C/C++ 互操作。本机 SDK arm64 sysroot 无 libpython。[CPython 交叉构建](https://docs.python.org/3/using/configure.html#cross-compiling-options)还需构建机 Python、目标配置和各扩展模块。仓库 `music_app.py`、`music_tags.py`、`music_core.py` 分别依赖 Tk、Mutagen、外部进程 | 未验证可内嵌 CPython，不能假设系统 Python、Tk 或既有可执行文件可用。Python 用于构建、合成音频、对照测试及独立通信实验，不随产品 HAP 安装 |
| Native | [华为 Node-API](https://developer.huawei.com/consumer/cn/doc/harmonyos-references/napi/)与 SDK 的 `native/build/cmake/ohos.toolchain.cmake`、`napi/native_api.h`、`libace_napi.z.so` | CMake 构建随 HAP 发布的共享库。ArkTS 创建授权文件描述符，工作线程处理音频，结果返回 UI 线程。工作线程不访问 ArkUI 或 JS 对象 |
| FLAC | [Xiph 官方源码及摘要](https://www.xiph.org/downloads/) 1.5.0，SHA-256 `f2c1c76592a82ffff8413ba3c4a1299b6c7ab06c734dee03fd88630485c2b920`。本机 SDK arm64 工具链编出 libFLAC.a | 使用 libFLAC 的流式 API，关闭 Ogg、命令行程序、示例和测试。只链接库目标。保留 COPYING.Xiph |
| TagLib | [上游 API](https://taglib.org/api/)提供 C++ 多格式标签读写，双许可证。官方 2.3.2 源包自带 utf8cpp，SDK CMake 在早期探测中编出 AArch64 libtag.so，当前产品构建使用静态 TagLib。`tfilestream.cpp` 的文件描述符构造收尾会 fclose | 在授权 fd 的副本上读取，不依赖传统绝对路径。仅写入独立副本，已按格式[检验多值、封面、歌词与音频](../../validation/harmonyos-v0.1.0/tag-copies.md)。保留许可和对应源包定位信息 |
| FFmpeg | [上游发行](https://www.ffmpeg.org/download.html)与[链接及分发说明](https://www.ffmpeg.org/legal.html)。现有两端调用不同平台的可执行文件。SDK sysroot 无预装 FFmpeg | [调试包实测](../../validation/harmonyos-v0.1.0/alac.md)使用重新构建的四个 ARM64 共享库和授权描述符，禁用 URL 协议、网络及自动探测。[源码与许可](media.md)单独列出。构建参数中的目标系统分支不能证明通用 Linux 二进制兼容 |
| fre:ac | 两标签的 `freac_engine.FORMATS`、`_boca_args`、`render` 与 [BoCA 组件开发套件](https://freac.org/downloads-mainmenu-33/361-component-development-kit)。现有实现依赖工作进程、BoCA 组件及外部编码器。Mac 包含 freac-1.1.7、fdk-aac-2.0.3 许可资料 | 复用预设标识与校验；移植整套程序还涉及 smooth、BoCA、插件查找、每个编码器的 ABI 和分发条款，未证明在 PC 可运行 |
| 编解码 | [AVCodec 官方格式表](https://developer.huawei.com/consumer/cn/doc/harmonyOS-guides/avcodec-support-formats/)列出 AAC、FLAC、MP3 编解码，ALAC 解码自 API 22 起，未列 ALAC 编码。容器和编解码器是不同能力，M4A 后缀不能判定为 AAC | 系统能力依机型而变。先通过 WAV 整数 PCM 与 libFLAC 独立工作。通过 [Native AVCodec 同步编码](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-Guides/synchronous-audio-encoding/)在 PC API 20 和 26 验证了 [AAC / MP3 导出](../../validation/harmonyos-v0.1.0/system-codecs.md)。AAC 的 M4A 封装使用 libavformat 以避免旧系统尾帧丢失。ALAC 的 16 / 24 位编解码已由本地 FFmpeg 库验证，不依赖系统播放能力 |
| 播放、元数据 | [AVPlayer](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-guides/using-avplayer-for-playback/)提供 fdSrc、prepare/play/pause/seek/setVolume、状态与进度事件。[AVMetadataExtractor](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-guides/avmetadataextractor/)提供标题、专辑、时长等 | 以状态机驱动操作，释放播放器后关闭描述符。媒体库读取不足的多值和碟号从标签库补充。解码失败要独立于转码和其他曲目处理 |

## 系统边界

| 项目 | 依据与实施边界 |
| --- | --- |
| 文件和外置盘 | [PC 指南](https://developer.huawei.com/consumer/cn/doc/doccenter-multi-device/bpta-pc-guide/)与[选择用户文件](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/select-user-file/)允许 DocumentViewPicker 选文件和目录。读写仅限用户授权范围。[持久权限](https://developer.huawei.com/consumer/cn/doc/harmonyOS-guides/file-persistpermission/)涉及 persist、activate、校验、撤销；保存 URI 字符串本身不等于持续授权。[外部存储说明](https://developer.huawei.com/consumer/cn/doc/harmonyOS-faqs/faqs-local-file-manager-66/)仅用作文件类型参考。PC 模拟器已验证选择器、桌面拖放、目录改名及同路径换目录的断开处理。真机 USB 热拔插、跨卷与重授权待验，宿主机上的外置盘测试不能替代 |
| 后台处理 | [长时任务](https://developer.huawei.com/consumer/cn/doc/harmonyOS-guides/continuous-task/)为 PC/2in1 开放 TASK_KEEPING，API 21 起 PC 无需对应系统 ACL。API 22 起另有特殊场景。仍需符合场景、权限、通知和生命周期要求。本包前台队列与最小化分开实测，锁屏、休眠及强制终止另验。[权限、后台与可移动音乐库核查](power-storage.md)列出 26.0.1 新能力边界 |
| 网络 | [Network Kit HTTP](https://developer.huawei.com/consumer/cn/doc/harmonyOS-guides/http-request/)和 [TCP/TLS](https://developer.huawei.com/consumer/cn/doc/harmonyOS-guides/socket-connection/)给出网络接口与 INTERNET 申请方式。局域网可达性、发现授权和证书校验需在目标设备复测。协议层不会因此自动得到 SFTP 或 SMB。先尝试用户挂载并授权的共享目录，再评估带主机密钥校验的 SFTP 库及 SMB 客户端 |
| 安全存储 | [Asset Store Kit](https://developer.huawei.com/consumer/cn/doc/harmonyOS-guides/asset-store-kit-overview/)适用于短凭据和令牌。连接配置只存别名；密钥类需求使用系统密钥管理接口。首版不收集账号、密码、订阅凭据、共享密钥。日志不写完整 URI、查询参数或外部错误原文 |
| AMDL | 两端正式版调用本机程序。[主应用与独立服务](amdl-architecture.md)已实现目录、链接、检索、任务、交付和校验。Linux ARM64 运行实测只覆盖独立 openEuler 客体和自有文件。华为融合开发引擎的实际转发、Apple 音频来源和登录尚未验证 |
| Navidrome | 1.1.0 manifest 以及 `nd_api/manage/engine/sync/remote` 定义客户端边界。[独立 ArkTS 分包](../../validation/harmonyos-v0.1.0/extensions.md)在 API 20 和 26 模拟器通过开发工具单独装卸。鸿蒙 7 自分发插件已能下载并核对，模拟器的系统安装服务返回 17700101，应用市场分发待验证。客户端采用 OpenSubsonic，默认只读，允许本次连接手动修改。停用时关闭会话。服务器助手需要单独实现。Windows 服务、Mac LaunchAgent 和下载的 Python 插件不能直接移植 |
| 更新 | [AppGallery Kit 更新接口](https://developer.huawei.com/consumer/cn/doc/harmonyOS-references/store-updatemanager/)用于上架后的检测和系统更新提示。GitHub 只能作为独立版本说明来源，严格筛选鸿蒙后缀、稳定版本与官方仓库，排除草稿及预发布。首次日志按平台和版本记录，与关闭后续自动提醒分开。禁止静默替换 HAP |
| 调试、签名和分发 | [调试概述](https://developer.huawei.com/consumer/cn/doc/app/agc-help-debug-overview-0000001955332054/)区分免签调试环境与真机。[自动签名](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/ide-signing-auto/)需开发者身份和设备，手工方式需证书、调试 Profile、匹配的包名和设备。[Stage 包结构](https://developer.huawei.com/consumer/cn/doc/harmonyOS-guides/application-package-structure-stage/)和[正式上架](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-Guides/ide-hmos-publish-app/)区分 HAP 和 App Pack（.app）。[PC 本地安装](https://developer.huawei.com/consumer/cn/doc/app/agc-help-local-installation-0000002825891543/)另核对 Developer ID 和 Profile。首发前确认正式身份、签名、隐私及许可、AGC 的 PC/2in1 类型，必须经项目所有者确认 |

## 架构和验收顺序

`entry/src/main/ets` 负责工作台以及能力生命周期。业务规则放入可单测的核心层。文件授权、播放器、配置、日志和系统服务放入适配层。`entry/src/main/cpp` 只传递数据、文件描述符和任务控制标识。媒体核心独立于 UI 和全局路径，可以在宿主上用相同 C++ 源码做合成回归。不要把宿主测试或 .so 编译成功记作鸿蒙设备验证。

第一关为官方工具编出可检查的 HAP。第二关在 PC/2in1 镜像上验证选取、读标签、试听、新文件输出、重启、窗口和资源释放。第三关用实体电脑复核音频硬件、外置存储、签名、折叠屏窗口与长期稳定性。任何缺项均记录环境及复现步骤。详细业务差异见[三平台对照](parity.md)。
