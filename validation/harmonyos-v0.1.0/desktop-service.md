# 本机下载服务与整曲传输验收

2026-12-20 UTC · Music 工作台 0.1.0 · `dev/harmonyos-0.1.0`

**两台 PC 模拟器均完成本机向导、文件和文本配对、收取整曲、转码、入库及播放进度验证。** 独立 openEuler 虚拟机上的 Go 服务可作为普通用户进程运行。联调使用开发机转发，尚未在华为 PC 上验证融合开发引擎。音频均为项目生成的《落日回旋》。没有使用 Apple 账号、Wrapper、订阅音频或真实用户文件。

- [开发包操作](../../harmonyos/docs/development-kit.md) · [下载服务](../../harmonyos/service/README.md) · [任务接口](../../harmonyos/docs/task-api.md)
- [历史整曲测试及片段反例](full-track.md) · [上游 Go 源码核查](../../harmonyos/docs/amdl-source-analysis.md) · [原有平台报告](amdl-reports.md)

## 本次开发包

源码提交 [5b98c49](https://github.com/DSHwithdsh/music-workbench-portable/commit/5b98c4971e789560240ccf3d81e0b1c56ded9b0f)。RC20 上的本地开发包名为 `MusicWorkbench-HarmonyOS-PC-AMDL-Dev-5b98c49.zip`，78,710,374 字节，SHA-256 为 `7a19eb175e524e5bcd04033d79426ada6611022bf6ce531468a4241985d90bdf`。未上传安装文件或发布正式版。

包内 `SHA256SUMS` 的 26 个文件全部通过。嵌套源码快照的 414 个文件逐个比对引用提交。开发阶段模块构建目录中的 HAP 和 HSP 各自只记录一个模块。打包时从 APP 提取的文件各自记录两个模块。对两批文件解包比对，仅 `pack.info` 不同，ArkTS 产物、动态库、资源等逐字节相同。以 [JSON 记录](desktop-service.json) 的 `kit_artifacts_sha256` 为交付文件摘要，`development_artifacts_sha256` 为编译目录文件摘要。主包和 Navidrome 分包请使用同一套。

解压 ZIP 后只使用包内程序再测。重新安装 `release/entry-default.hap`，在两台模拟器运行向导测试。以包内启动器、Go 服务和源码中的 HTTPS 测试程序在独立 Linux 重现整曲测试。两个系统各自的 38 个请求区间、原始 ALAC、转码副本和音频校验记录与相应的打包前测试一致。解压出的脚本和 Linux 程序还通过了脚本级的只读启动、显式文本模式、异常重启、私有清单、断开与停止测试。

**公开 Apple 曲库核对**。在 API 20 用本次 ZIP 的主包解析美国区公开链接，查询到《Nocturne》（歌曲编号 `531446365`，显示 3:39）。只连接含《落日回旋》的测试服务时，点击「下载」后出现「当前来源未找到可下载的歌曲」，队列保持 0。重新从模拟器取回原输出目录，三份成品与查询前逐字节一致，测试文件源也没有新增请求。未取试听片段或该曲音频。

**独立分包**。API 20 和 26 的开发包复验开始时只有主程序。完成整曲测试并退出后，用包内 `tools/navidrome_module.py` 装入同套 `release/navidrome-default.hsp`。重开扩展中心可见「已安装 · 系统分包」。正常关窗后仅移除 Navidrome，再次启动主程序，仍可进入「本机服务设置」。这一步使用开发连接，应用市场按需安装和本地自分发插件的状态仍见[独立复测记录](extension-simulator.md)。

## 在哪里运行

| 层级 | 环境 | 本次实际验证 |
| --- | --- | --- |
| 开发机 | macOS 27.2.1 ARM64，DevEco Studio 26.0.0.865，SDK 26.0.0.105，Go 1.27.5，FFmpeg 8.1.4 | 源码对照，C++、TypeScript、Go、文件与大音频回归，交叉编译，接入公开合成曲 |
| 鸿蒙构建 | 2in1，arm64-v8a，最低 API 20，目标 API 26 | release APP、HAP、两类可选 HSP 及 debug 构建，未签名。模拟器仅安装 release 主 HAP |
| 官方 PC 模拟器 | 6.0.0.48 SP31 API 20，7.0.0.107 SP8 API 26 | 实际安装、启动、向导、配对、下载、转码、试听、退出 |
| 独立 Linux | openEuler 24.03 LTS-SP3，内核 6.6.0-132.0.0.111.oe2403sp3.aarch64 | 一次性虚拟机，不挂载宿主机磁盘，没有虚拟网卡。套件启动器和服务使用 UID 1000，HTTPS 测试源在同一虚拟机回环接口 |
| 华为 PC | 未接入 | 无真机验收。未验证系统自身的 localhost 转发、共享目录、睡眠、电源管理和真实音效 |

开发目录、模拟器镜像、Linux 镜像与临时转码均放在 RC20 或该盘承载的工作卷。产品仍将应用与设置留在内置盘，音乐文件可使用用户授权的其他位置。

## 连接和进程

| 场景 | 实测结果 |
| --- | --- |
| 引导 | 两台模拟器显示各自 API 和缓存分区可用空间。选择「在线清单」「我的音乐目录」「先试一首」时，说明与终端命令同步变化，支持返回和稍后设置。API 20 有转发版本提示 |
| 未接通端口 | API 26 选择真实连接文件，关闭反向转发时检查失败，不显示配对码输入框。开启转发后原地重试成功 |
| 只读目录 | Linux 以普通账户读取 root 所有、不可写的包目录，自动显示公开文本。两台模拟器拒绝截断输入，接受完整文本。核对终端与应用指纹后才执行配对。未写连接文件 |
| 可写目录 | 连接文件通过专用测试目录交给系统文件选择器。双方核对指纹，HAP 配对后可检索一首。主动断开收到确认，普通关窗也触发服务退出 |
| 故障恢复 | Linux 测试只结束自己启动的子进程。启动器重新拉起后换用新证书、新连接文件和配对码。重新配对、下载、核对回执、断开、清理私有临时目录均通过。旧连接文件可能保留，不能再用 |
| 退出 | 实际检验 SIGTERM、客户端断开和窗口正常关闭。普通用户脚本退出后，没有本次临时程序。连接文件模式只回收自己生成且未被更换的文件。10 分钟未配对及 2 小时会话到期使用 Go 测试时钟验证 |
| 旧版兼容 | 用固定上游的元数据、进度和事件代码处理合成曲《远山》。新服务按歌曲、专辑、艺人、歌单编号匹配成功。Windows、macOS 0.4.1 生成的合成报告各自验证通过 |

用户启动融合开发引擎与脚本。HAP 不自动安装、探测或退出引擎。用户选择直连 HTTPS 或本地文件时，不需要该可选服务。服务在一次会话内支持断点重试。进程重启后必须重新配对和重新提交。

**截图均来自隔离模拟器**。[鸿蒙 6 版本提示](screenshots/desktop-service/setup-api20.png) · [鸿蒙 7 环境](screenshots/desktop-service/setup.png) · [在线模式](screenshots/desktop-service/online.png) · [粘贴前](screenshots/desktop-service/paste.png) · [传输中断](screenshots/desktop-service/interrupted.png) · [重试成功](screenshots/desktop-service/complete.png)

## 整曲证据

两台模拟器分别对两种源文件执行三种输出。每次选择新建空目录，回传输出目录后用 [full_track.py](../../harmonyos/tests/full_track.py) 校验。完整摘要、采样帧和播放器读数见[结构化记录](desktop-service.json)。

| 输入与输出 | API 20 字节 | API 26 字节 | 校验 |
| --- | ---: | ---: | --- |
| 随包 FLAC → 原文件 | 2,193,776 | 2,193,776 | 逐字节一致 |
| 随包 FLAC → ALAC | 3,245,815 | 3,245,815 | 解码后与原文件相同，22,050 Hz 单声道 |
| 随包 FLAC → AAC | 2,840,427 | 2,840,428 | 44,100 Hz 单声道，时间轴 192 秒 |
| HTTPS ALAC → 原文件 | 9,830,442 | 9,830,442 | 逐字节一致 |
| HTTPS ALAC → FLAC | 7,874,466 | 7,874,466 | 解码后与参考 PCM 相同，44,100 Hz 双声道 |
| HTTPS ALAC → AAC | 6,281,399 | 6,279,603 | 44,100 Hz 双声道，时间轴 192 秒 |

- **实际中断与恢复**。在隔离 Linux 中，测试 HTTPS 服务未提供测试凭据时返回 401。给 Go 服务指定仅该测试账户可读的临时文件后读到在线清单。服务每段取 262,144 字节，文件源在 4,194,304 字节处人为返回一次 503。界面显示失败和已收 4 MiB，重试后从该字节继续。核对两台设备对应的源端请求序列，均为 38 段成功传输，最后一字节为 9,830,441，未从头重传。授权文件始终留在一次性虚拟机内。
- **实际公网**。开发过程中另用 macOS ARM64 构建的同一 Go 服务访问[固定版本的合成曲清单](https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/3859ba67e141c691a24a939607727261cb4199fc/validation/harmonyos-v0.1.0/http-source/full.json)，交给 API 20 模拟器。三种输出均与同设备随包测试的摘要一致。此项与 openEuler 内的隔离 HTTPS 测试分开记录。
- **完整性和播放**。每批恰好三件成品，没有遗留分段文件。三项均有标题、艺人、专辑和 192 秒时间轴。AAC 检查解码信号、首尾和持续时间，不要求有损文件的字节相同。两台模拟器将随包曲的三种输出分别加入音乐库，开始播放，再跳到约 189 秒，三种格式都走到 192,000 毫秒。未检测真实扬声器，也没有连续听完整首。
- **调试中修正**。多种 M4A 导出时，首曲预览现在显示自动编号。切换启动方式后，命令与说明曾不同步，改用独立的界面条件分支并新增 [desktop_setup.py](../../harmonyos/tests/desktop_setup.py) 回归。API 20 键盘自动输入使用先聚焦再写入文本的方式。
- **来源限制**。Apple 搜索结果提供目录信息。可选服务处理现有成品和用户指定的可交付音频，不生成 Apple 音频，也未接入 Apple 账户。Navidrome 在本次流程中没有参与。

## 自动检查和复测

- 两次构建命令为 `MWB_BUILD_MODE=app bash tools/build.sh --offline` 及 `MWB_BUILD_MODE=debug bash tools/build.sh --offline`。保留工具链原有的模块版本、HAR 和未签名提示。独立 DevEco 工程和缓存目录均在开发卷。
- 宿主 `bash tools/test.sh --offline` 设置 `MWB_LONG_TEST=1`、`MWB_TEST_SERVICE=1`、`MWB_REFERENCE_ROOT` 及 `MWB_TEST_FFMPEG`。包括双方正式版各 33 组下载输入、各 18 组路径及 6 组重复候选。600 秒 24 位 WAV 经 FLAC 回转后与原 PCM 一致。用时仅代表开发机，未推算真机性能。
- 在 `harmonyos/service` 执行 `go vet ./...`、`go test -race -v -count=1 ./...`，使用原有 `MWB_INTEROP_DIR` 和 `MWB_REPORT_TEST_DIR` 合成夹具。25 项顶层测试通过，无跳过。另将测试交叉编译到 Linux ARM64 同样通过，并额外通过上游进度边界测试。在线清单预检还验证了两项 403、404 从列表移除，三项可读对象保留。
- 在仅供测试的 PC 模拟器安装主 HAP，打开未连接的「下载与任务 → 音乐下载」，运行 `python3 -B tests/desktop_setup.py "$HDC_TARGET"`。脚本要求本机回环地址、模拟器标识及工作台的窗口内容，不输入凭据。实际整曲联调用独立虚拟机、VSOCK 和 HDC 反向转发 TCP 17890，结束后移除转发。测试不需要启用输入法或应用市场服务。

### 在独立 Linux ARM64 重现

以普通用户执行，预先解压开发包及其源码。设置 `KIT` 为开发包根目录，切换到源码的 `harmonyos` 目录。需要 Python 3、Go 1.24 及以上、FFmpeg 以及未被占用的回环端口 17890。测试仅结束它自己创建的进程。只测试随包曲、启动器、恢复和文本连接时执行第一条即可。后四条增加私有 HTTPS 服务和整曲重试。

```bash
python3 -B tests/test_desktop_service.py "$KIT"
T=$(mktemp -d)
CGO_ENABLED=0 go build -o "$T/origin" tests/https_origin.go
python3 -B tests/full_track.py create "$T/input" ffmpeg
python3 -B tests/test_desktop_service.py "$KIT" "$T/origin" "$T/input/music/落日回旋 #1 & 100%.m4a"
```

本轮在开发机生成合成源和 ARM64 测试程序后，将它们带入离线 Linux 复验。需要核对 HAP 输出时，沿用[原测试说明](full-track.md)的 `check`、`check-sample`。核对私有文件来源时，先不提供测试凭据发起一次清单预检，再用同一来源完成下载，随后运行 `python3 -B tests/full_track.py online-ranges "$T/input" "$T/fixture.log"`。该日志仅指隔离测试源输出，不采集真实服务日志。

## 华为 PC 待验收

1. 按[华为安装说明](https://consumer.huawei.com/cn/support/content/zh-cn16114629/)准备融合开发引擎。依照[引擎设置](https://consumer.huawei.com/cn/support/content/zh-cn16114638/)开启 TCP 17890 的 localhost 转发。停用所有开发转发，只在 Linux 中监听回环。若访问不到，记录具体引擎版本和监听条件，不扩大监听范围。
2. 通过[开发包指南](../../harmonyos/docs/development-kit.md)先用随包曲验证可写共享、只读共享、跨系统公开文本粘贴和正常关窗。随后验证实际 HTTPS、文件源被移除、网络切换、中断、外置盘换盘、锁屏与合盖。系统配置或账户权限不允许操作时记录失败。
3. 验收真实安装方式、开发签名、磁盘占用、引擎资源释放和正常退出。工作台停止自己的服务，融合开发引擎由用户控制。未进行真机安装或正式发行。
