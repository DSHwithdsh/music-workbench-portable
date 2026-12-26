# 鸿蒙 PC 开发交接 · 2026-12-26 UTC

分支 `dev/harmonyos-0.1.0`，当前版本 0.1.0。代码、测试和资料仅在 `harmonyos/` 及 `validation/harmonyos-v0.1.0/`。以 Windows 0.4.1 的用法、设置和业务顺序为准，参考 macOS 0.4.1 实现。下载是主功能。Navidrome 可独立装卸，应用内安装仍待真机确认。

## 从这里接手

本次开发包以 `15a4ddc` 为准。下载工具重新编译，未变动的 HAP、HSP 和 APP 沿用 `5b98c49` 的构建。包内 Linux 程序已与实测文件逐字节核对。解压复验通过，见[开发包摘要与联网结果](../validation/harmonyos-v0.1.0/openeuler-fetch.md#开发包复验)。

最新进度见 [openEuler 取歌验收](../validation/harmonyos-v0.1.0/openeuler-fetch.md)和[命令示例](service/README.md)。`--lookup-apple` 已在 macOS 和独立 openEuler 直接联网验证。使用 `--fetch-to` 可以从允许导出的独立 HTTPS 文件源取整曲，核对曲长和 SHA-256，再把生成的本地清单交给工作台。API 20 和 26 均收到了 192 秒合成曲，产物已拉回校验。

单独测试了 Mac 固定源码中的曲目结构、进度和成品事件。完整上游程序和 Wrapper 均未部署，未从 Apple 取得整首音频。开发包只使用自有 Go 程序。后续应先在华为 PC 上验证去掉 HDC 的同机连接。对接真实音源时需要可交付文件的接口，勿向用户索要账号或会话。

| 提交 | 进度 |
| --- | --- |
| `e3a6f98` | 把 Apple 目录检索、连接下载服务、下载队列、暂停续传、批量转码和可跳过指南接入主应用。独立 openEuler 测试通过 |
| `9dc5c28` | 增加 release 模式 APP 构建与检查。前一提交生成的 APP 内 HAP 在 API 26 模拟器实测 |
| `bbb72d3` | 按 Windows 默认目录保存，可选补空标签。识别已有音频编号、MP3 文本和专辑艺人。子目录查重，保护已有歌词和手动改动。完成宿主回归和未签名 APP 编译 |
| `3f03616`、`fa220ef` | 独立服务和 HAP 均能使用 Windows / macOS 0.4.1 的 verified 成品报告。原生离线导入无需运行 Linux，增加批量入库 |
| `52b31ac`、`aaf640e` | 服务支持远程清单、检查来源及断点重试。设置中有独立鸿蒙更新提醒，启动自动检查默认关闭 |
| `6a5fb38`、`c82b244` | 两秒公开合成音阶及原生 HTTPS 直连。系统证书、禁跳转、逐段核对，普通 release HAP 在 API 20 / 26 完成公网下载、三种输出和入库 |
| `a455254` | 修正 AAC 开头预留及末包时间。29 组宿主、两个系统各 4 段扫频。实际无缝播放待真机 |
| `a8ec2ec` | Navidrome 首轮客户端、保险箱、歌单、收藏与评分双系统实测。后续使用单独的 HSP 取代选装构建 |
| `7dd9cfd` | 双模拟器实测 HSP 独立装卸和直连 HTTPS 清单。主包单独安装即可下载和转码 |
| `b760fcd` | 按当前鸿蒙标签查找 Navidrome 原生插件。独立测试程序核对公开附件与合成发布记录 |
| `233a397` | 本地开发包工具，附源码和校验文件。干净构建实测通过。相同版本的不同构建可能使用不同的资源编号，系统分包要与主程序成套使用 |
| `32e5912` | 开发包的分包装卸工具按清单核对 HSP 摘要，避免混用不同批次的同版本分包 |
| `2e56e46` | Navidrome 在 API 20 / 26 上的市场安装复测。随后用此版本复现时长为 30 秒的片段被记为完整歌曲 |
| `3859ba6` | 公开合成整曲《落日回旋》及中断测试源。可直接用固定版本的 HTTPS 清单验证 3 分 12 秒的下载 |
| `7454476` | 下载与复用前对照预期时长，验证短片段不会以整曲归档 |
| `5b98c49` | 可选 openEuler 单次下载服务、三步向导、普通用户启动器、文本与文件配对、在线清单、重启与退出测试。使用[本次开发包校验值](../validation/harmonyos-v0.1.0/desktop-service.md) |

[构建](README.md) · [开发包用法](docs/development-kit.md) · [双系统验收及包摘要](../validation/harmonyos-v0.1.0/amdl.md) · [AMDL 来源](docs/amdl-source-analysis.md) · [架构](docs/amdl-architecture.md) · [接口](docs/task-api.md) · [启动下载服务](service/README.md)

**目前可以检索 Apple 曲库、按来源筛选、收取完整音频、转码和入库。尚不能直接从 Apple 获取整首音乐。** 服务支持选定目录、AMDL 成品事件、专辑和歌单清单及指定 HTTPS 文件来源。没有运行 Wrapper 或接入 Apple 登录。合成音频测试不能说明真实 Apple 下载引擎已适配。

本地应用、设置和必要缓存放内置盘，音乐库和成品可选外置盘。开发机上模拟器、构建区和虚拟磁盘继续放 RC20。未完成真机安装、无开发转发的同机融合引擎通信、硬盘热拔插、真实碰传及硬件性能验收。保留系统红白、红黑配色，拖入转码与标签页面。

## 最近的实测与继续步骤

先看[本机服务的启动、重启与断开验证](../validation/harmonyos-v0.1.0/desktop-service.md)。主程序有「本机服务设置」，开发包带 `service/start.sh`，支持随包样例、专用目录和 HTTPS 清单。openEuler 普通账户可用，解压目录只读时使用公开连接文本。已在隔离的 Linux ARM64 环境验证进程恢复，鸿蒙 PC 模拟器通过 HDC 转发验收。下一步在华为 PC 去除 HDC 转发后，检查引擎自带 localhost 映射能否访问 Linux 中仅绑定 127.0.0.1 的进程。用户仍需启动引擎和脚本。没有接入 Apple 整曲文件服务，勿向用户索取账号。

先看[整曲验证、复现命令和包摘要](../validation/harmonyos-v0.1.0/full-track.md)。主程序会比较当前选中曲目的目录时长或来源声明的 `durationMs` 与实际音频。相差超过两秒且文件偏短时，不保存或复用该文件。未知时长仍无法区分完整短曲与片段。下一步优先在鸿蒙 PC 真机复测公开合成曲，再验证自有音源和实际同机服务。当前 Apple 检索能返回歌曲信息，直接取 Apple 整曲仍缺少可导出文件的来源。不要收集用户的账号密码或用试听片段代替整曲。

可选扩展另见[Navidrome 模拟器复测](../validation/harmonyos-v0.1.0/extension-simulator.md)与[复现方法](tests/extension_probe/README.md)。开发分包可以装卸、重装，启用设置保留。两台隔离模拟器均已确认应用市场首次使用提示。API 20 市场实际读到 HSP，但未签名调试应用缺少应用标识。API 26 后台服务仍未响应。下一轮应准备同一调试证书和 Profile 签出的主包及市场分包，重新验证市场任务。鸿蒙 7 自分发插件仍需单独验证。

1. 优先跑[公网直连样例](../validation/harmonyos-v0.1.0/direct.md)。现在可点「通过清单链接」，粘贴原始文件地址并点「读取并核对」。也支持选取文件后指定目录。样例令牌留空。验证期间关闭 HDC 端口转发。再试[旧版报告导入](../validation/harmonyos-v0.1.0/archive-local.md)和[配对服务中断重试](../validation/harmonyos-v0.1.0/https-downloads.md)。三条路径可分别使用。已复测单次选歌、多输出、小窗口及取消失败项。输入法断词时切英文输入或使用粘贴。
2. [AAC 播放时间复测](../validation/harmonyos-v0.1.0/aac-playback.md)有独立验收脚本。新设备需确认实际编码延迟、首尾信号与扬声器播放。实际码率由系统决定。
3. 在目标华为 PC 上分别记录应用安装、目录重新授权、热拔插、休眠和退出。需要独立服务时再验证融合引擎 openEuler ARM64、共享文件与无开发转发的 localhost。普通 HTTPS 直连不需要该环境。配对信息、临时授权、目录和会话均应独立验证。
4. 保留 Windows 的链接草稿、任务顺序、已有文件保护与多值补空规则。目录检索和音频来源分开。只连接用户有权导出的文件，不能根据 Apple 目录结果推断可取得整曲。不迁移其他平台账号会话。
5. [扩展装卸](../validation/harmonyos-v0.1.0/extensions.md)使用一份主程序。开发时使用同批 `navidrome-default.hsp`，不要用 `bm uninstall` 卸载整个工作台。API 26 的 `mwbnavlocal.hsp` 属于另一条自分发通路，模拟器安装时返回 17700101。两类 HSP 不通用。
6. [在线安装](../validation/harmonyos-v0.1.0/extension-release.md)只查询同版本 `+harmonyos`，不读取 Latest。公开目录尚无鸿蒙正式附件。打包时确保 `mwbnavlocal.hsp`、`mwbnavlocal.hsp.sha256` 和 HAP 中固化的摘要来自同一批构建。
7. [更新提醒](../validation/harmonyos-v0.1.0/updates.md)只读公开 GitHub 发行记录，只匹配 `+harmonyos`，没有自动安装。切勿修改其他平台、全局 Latest 或自行发正式版。首发需项目所有者确认。

测试只用合成数据。不要提交账号、配对信息、私有音乐、证书、签名配置、原始日志或虚拟机磁盘。
