# AMDL 与鸿蒙 PC 同机服务

2026-12-19 更新。原先的 0de06d4 仅包含独立传输实验。当前主应用已接入 Apple 公开目录、配对、下载检索、任务队列和音频成品交付。可查阅[服务启动说明](../service/README.md)、[源码核查](amdl-source-analysis.md)、[实际架构](amdl-architecture.md)、[接口约定](task-api.md)和[主应用测试](../../validation/harmonyos-v0.1.0/amdl.md)。未验证 Apple 直接音频来源及华为实机同机通信。

2026-12-20 已加入三步「本机服务设置」、普通用户启动器和 HTTPS 清单取件。服务可用回环地址单次配对，断开后自行退出。配对可用文件或公开连接文本，启动器在进程崩溃时最多重试两次。见[独立 openEuler 和 PC 模拟器实测](../../validation/harmonyos-v0.1.0/desktop-service.md)。引擎本身仍由用户操作。

## 现有正式版到底提供了什么

| 源码 | 可复用的部分 | 需要适配的部分 |
| --- | --- | --- |
| [Windows 95dc59f 的 music_core.py](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/src/music_core.py#L285-L425) | 链接识别、进度和失败记录等业务语义 | `download_command` 构造本地下载器命令，`Pipeline` 在第 530 行启动进程。[service_manager.py](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/src/service_manager.py#L221) 管理 Windows 和 WSL 环境 |
| [macOS 964782a 的 music_core.py](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/src/music_core.py#L342-L482) | 同类状态检查、链接、命令、进度和重试 | 第 609 行依赖本地进程。[mac_service.py](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/src/mac_service.py#L57) 和 [mac_docker_setup.py](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/src/mac_docker_setup.py) 管理 Mac 端服务及 Docker |
| 鸿蒙 [Catalog.ts](../entry/src/main/ets/core/Catalog.ts) 和 [Downloads.ets](../entry/src/main/ets/adapters/Downloads.ets) | 解析链接、目录查询、专辑展开、查重、传输与失败重试 | 通过新增 HTTPS 接口交付已有音频。两个正式版没有共同提供远程任务服务 |

[原始代码复用实验](../../validation/harmonyos-v0.1.0/reuse.md)已在独立 openEuler ARM64 环境运行两个正式版的离线目录测试及抽取的 35 个相同函数。Linux 可选层能够沿用 Python 规则。原生程序继续独立运行。

## 一台电脑能否完成

[华为的说明](https://consumer.huawei.com/cn/support/content/zh-cn16091898/)把融合开发引擎称为 Linux 子系统。鸿蒙是电脑的主系统，引擎管理虚拟化环境，当前提供的 Linux 发行版为 openEuler。Docker 属于 Linux 环境内可选的工具。普通鸿蒙应用仍按 HarmonyOS 的 SDK、签名和文件授权规则运行，不应把 Linux 的可执行文件作为鸿蒙的原生动态库加载。

优先验证同机方案。鸿蒙原生程序持有窗口、选择器授权、播放、文件检查和处理队列。用户可以在符合条件的系统上自行启动融合开发引擎，在其中运行一个只提供授权任务的服务。客户端使用固定的用户确认地址。系统未装引擎时，本地工作台所有离线功能应继续可用。用户自有的独立服务可作为后续兼容选项。

- [华为融合开发引擎概述](https://consumer.huawei.com/cn/support/content/zh-cn16114608/)说明了虚拟化环境、资源配置和文件共享。Linux 侧的运行时与 HAP 内的原生库属于两个不同环境。Python 业务代码需要按依赖和操作系统接口分层审查。
- [华为 FAQ 第 15 项](https://consumer.huawei.com/cn/support/content/zh-cn16091898/)将 Docker 支持指向 HarmonyOS 7.0 及以上。FAQ 还提到 openEuler、服务管理、内核、USB 和 HiShell 命令的限制。应在目标系统复核引擎版本、架构、发行版、镜像、容器运行时和系统补丁，不能推定现有 Mac 环境可搬到引擎中。不要依赖 `systemctl`、USB 直通或未公开的应用内 Shell。
- [华为 7.0 引擎设置](https://consumer.huawei.com/cn/support/content/zh-cn16114638/)提供虚拟机运行期间生效的 localhost 转发。NAT 适合需要访问外网的场景，Host-only 隔离外网。官方示例使用浏览器，普通第三方签名 HAP 仍需实测。查阅当前商业 SDK 的 API 声明后，尚未确认普通应用有公开 API 自动安装、启停或管理引擎。不要将 HiShell 下的 `loh` 当作 ArkTS 接口。
- 在引擎内直接运行一个受约束的服务更便于首轮验证。容器路线还要验证第二段端口映射、镜像授权和磁盘开销。引擎磁盘、swap、镜像和快照都可能占用内置空间。避免共享用户主目录和整个外置盘。

## 测试范围与下一步

[同机通信实验](../../validation/harmonyos-v0.1.0/loopback.md)已在 2in1 模拟器验证 ArkTS Network Kit 经 HDC 转发获取合成 WAV。该试验回答了应用能否使用经转发的回环 HTTPS 连接，不包含真实的融合开发引擎、容器、AMDL 或媒体账号。

第二轮[联合验证](../../validation/harmonyos-v0.1.0/companion.md)把另一端换成独立 openEuler ARM64 虚拟机中实际运行的服务。在开发机转发下验证了 HTTPS、临时配对、两种长度的合成音频、断点恢复、取消、同名保护、目录替换拒绝、回读和回执。可使用[独立验证工程](../tests/companion/README.md)在具备条件的真机复测。当前同时有两处实验替代了真实部署环境，即模拟器代替已签名的设备应用，HDC 和开发机转接代替华为引擎的 localhost 转发。

建议先在真机关闭 HDC 反向转发，在引擎内只开一个 `127.0.0.1` 测试服务，启用系统 localhost 转发。分别记录浏览器、签名 HAP、内网另一台本人拥有的测试设备的预期结果。后者不应能访问此服务。若引擎无法转发客体回环监听，记录限制，不改为向所有网卡公开。再验证断连、休眠、重启、用户切换和一次性配对。未验证前保留手动启动与明确的连接提示。

### 当前接口和适用范围

实际字段以[任务接口](task-api.md)为准。已有音乐库与转码离线运行。用户主动连接服务后才查询服务可提供的音频。会话凭据只留在内存中。
