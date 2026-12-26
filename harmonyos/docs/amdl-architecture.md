# 鸿蒙 PC 下载架构

**使用顺序以 Windows 0.4.1 为准。** Mac 0.4.1 用于核查上游、数据结构、ARM64 构建和本机服务边界。此分支的产品 HAP 已接入实际检索、下载队列和本地处理。Apple 账户登录和 Apple 音频源仍未接入。

## 用户看到的流程

openEuler 也能独立接收文件。可选的 [Apple 公开目录查询](../service/apple.go)只处理曲目资料。[取歌命令](../service/fetch.go)按链接中的编号选择来源。只有指定的 HTTPS 清单提供可导出文件，才会请求音频。目录客户端和文件客户端各自构造请求，文件服务令牌不会传给 Apple。[核对长度和媒体结构](../service/duration.go)后生成本地清单，后续配对和离线导入均沿用原协议。对比[真实目录与合成曲测试](../../validation/harmonyos-v0.1.0/openeuler-fetch.md)。

1. 首次启动可以跳过指南。输入关键词选地区查 Apple 曲库，或在「下载与任务」直接查服务提供的歌曲。用户本地音乐库有独立搜索入口。
2. 选取已核对的本机成品、直连 HTTPS 文件目录或连接工作台服务后，可在 Apple 结果点「只看可下载」。客户端只发送结果的类型、地区和编号。查不到提示「未找到可下载的歌曲」。未连接时引导选择来源，网络异常时保留选择并提示重试。
3. 勾选单曲、打开专辑或使用批量链接。下发的是当前选择。已有链接草稿保留，只有明确点「查询全部链接」才一起查询。整张专辑和歌单按可用歌曲拆分，多种音源可按格式筛选。不会把目录中缺失的音频算作已下载。
4. 选择原文件或一种以上的输出，确认目录并开始。每首歌有独立的进度、暂停、继续、取消和失败重试。原文件通过摘要核验，转码副本使用现有的本地处理核心。点击「加入音乐库」后可试听、检查标签或归档。
5. 安装和设置交给系统管理。用户可把输出和音乐库留在外置盘。不在外置盘失联时回落到内置音乐目录。换盘后需要复核原目录或重新选取。默认库重选会询问是否记住。

## 分层

| 位置 | 责任 | 运行条件 |
| --- | --- | --- |
| [AppleDirectory.ets](../entry/src/main/ets/adapters/AppleDirectory.ets) 与 [Catalog.ts](../entry/src/main/ets/core/Catalog.ts) | 明确触发的 Apple 公开目录查询、地区、类别、专辑、艺人、选择和返回、离线拆分链接 | HAP 可单独使用，公开检索需要网络 |
| [Downloads.ets](../entry/src/main/ets/adapters/Downloads.ets) 和 [DownloadPlan.ts](../entry/src/main/ets/core/DownloadPlan.ts) | 当前草稿、查询、分页、筛选、查重、输出计划、队列、失败项 | ArkTS。配对后才能查询工作台服务，文件源直连在用户点击核对时才发请求 |
| [ArchiveClient.ets](../entry/src/main/ets/adapters/ArchiveClient.ets) | 读取报告或便携清单，核对文件，提供本地检索、分段读取和校验。与 HTTPS 来源共用下载队列、转码及入库。 | 只认本次选择的成品目录。未用目录扫描代替报告。 |
| [HostedClient.ets](../entry/src/main/ets/adapters/HostedClient.ets) 和 [Origin.ts](../entry/src/main/ets/core/Origin.ts) | 在原生应用内核对 HTTPS 清单、选歌并分段读取，与本地成品共享索引和队列 | 用户输入清单直链或为选中的本地清单指定固定目录。可选本次连接的访问令牌，要求系统信任证书 |
| [AMDLClient.ets](../entry/src/main/ets/adapters/AMDLClient.ets) | 连接文件、证书和公钥校验、会话和分段协议。API 23 以上使用 Network Kit，较早的系统走可禁用重定向的 RCP 分支 | 必须有实际可用的系统能力。未验证的系统不能仅看编译结果下结论 |
| [DownloadJob.ets](../entry/src/main/ets/adapters/DownloadJob.ets) 和 [DownloadFile.ets](../entry/src/main/ets/adapters/DownloadFile.ets) | 一次只收取一首，检查输出授权、空间、字节数和 SHA-256。支持同一会话内的分段续传，成品回执和副本重试 | 由 HAP 保管文件描述符。服务不知道鸿蒙的输出路径 |
| [core.cpp](../entry/src/main/cpp/core.cpp) 和 [metadata.cpp](../entry/src/main/cpp/metadata.cpp) | 独占创建暂存文件，检查卷和文件身份，读回校验，原样发布或转码。多值字段、封面、已有标签受保护 | C++ 与 Node-API。转码需要可用的私有临时空间，AAC / MP3 按系统编码器能力展示 |
| [独立服务](../service/README.md) | 索引指定目录、解析已完成的 AMDL 事件、关联 Windows 格式的曲目清单、按固定 HTTPS 来源取可交付文件、管理任务 | 优先研究同机 openEuler ARM64，支持用户自己的电脑。无界面，不启动 Shell、Wrapper、容器或插件。无 Python 运行时依赖 |

[Apple Search API](https://developer.apple.com/library/archive/documentation/AudioVideo/Conceptual/iTuneSearchAPI/Searching.html) 供查询目录。应用按操作请求歌曲、专辑、艺人和目录缩略图，并保留打开 Apple Music 的入口，不把预览链接当音源或把目录图片自动写入音乐文件。公众分发前还需核查当前地区的目录、图像展示及品牌规则。音乐来源需能提供相应的完整文件。可参考 [MusicKit](https://developer.apple.com/musickit/) 与 [Apple 媒体服务条款](https://www.apple.com/legal/internet-services/itunes/cn/terms.html)。不提取账号密钥或迁移现有会话。

### 下载文件暂存

API 20 的文档选择器允许新建文件，但模拟器拒绝清理本次创建的暂存文件。API 20 至 25 将单首缓冲放入私有缓存，立即去掉临时文件名，任务释放后回收。写入前再次检查所选目录，成品位置不变。API 26 先在目标目录独占创建暂存文件。所有系统的转码另需应用临时空间。详见[测试结果](../../validation/harmonyos-v0.1.0/amdl.md)。

## 本机服务如何启动和退出

1. 用户选择「本机服务设置」后，ArkUI 显示设备 API 和应用缓存分区的可用空间。它不把这些数值当成 Linux 版本、服务状态或 Linux 可用空间。
2. 用户按[华为安装指南](https://consumer.huawei.com/cn/support/content/zh-cn16114629/)准备引擎并运行开发包的 [start.sh](../service/start.sh)。[华为 FAQ](https://consumer.huawei.com/cn/support/content/zh-cn16091898/)说明当前不支持 systemctl，且共享目录的文件可能属于 root。启动器以普通账户运行，从包内复制并校验程序到 Linux 个人目录，不执行共享目录里的二进制，不修改系统自启。只读目录可改用公开连接文本。
3. 程序只监听回环端口，默认提供一首随包合成曲。选定本地目录时只索引该目录，使用 `--catalog-url` 时按用户明确给出的 HTTPS 根目录取清单和文件。HAP 不下发 shell 指令、任意 URL 或文件系统路径。检索和文件传输仍走[同一任务接口](task-api.md)。
4. HAP 检查连接，再由用户核对指纹和配对。服务只接收本次会话。程序在正常断开、超时或收到终止信号时结束。启动器可恢复异常崩溃的子进程，不接管整个引擎。新的服务身份必须重新配对。

目前尚未找到可由普通 HAP 无人值守安装并启动融合开发引擎的公开 API。华为介绍的终端工具与 ArkTS 应用接口需要区分。参见[实测和真机步骤](../../validation/harmonyos-v0.1.0/desktop-service.md)。

## 哪些工作可以在一台电脑上完成

本地播放、音乐库、整理、转码、标签编辑和 Apple 公开目录操作都由原生 HAP 承担。已有文件可以离线导入。使用带有清单的 HTTPS 文件服务时，HAP 可直接取回完整文件，**无需另一台 Windows 或 Mac，也无需在同机安装 Linux**。如需工作台配对、批量索引和来源端管理，可另行运行独立服务。真机仍待验收。

[华为官方说明](https://consumer.huawei.com/cn/support/content/zh-cn16091898/)介绍的融合开发引擎提供 openEuler 虚拟化 Linux 环境。下载服务可作为普通用户程序运行，不依赖 Docker、桌面守护进程或 USB 直通。它的 Linux ARM64 可执行文件不属于原生 HAP。[系统 localhost 转发说明](https://consumer.huawei.com/cn/support/content/zh-cn16114638/)提供了同机通信的候选路径。开发机上的模拟器与独立 openEuler 虚拟机之间使用了开发转接，不能证明原生 HAP 可以直接访问实际引擎。

- 在目标设备检查开发引擎版本、CPU、共享目录、程序运行许可、localhost 转发和防火墙。关闭 HDC 转发复测配对。若回环地址不可达，先记录失败原因。
- 测试合盖、锁屏、挂起、进程回收、网络切换、外置盘热拔插、同一路径换盘、重启和取消清理。当前服务每次启动重建索引，客户端暂停、续传限当前进程和会话。强制终止可能留下专用 `MWB-*.part` 文件，不扫描删除未知残留。
- 校验扬声器、热键、拖放、缩放和折叠形态。开发者调试和本地安装在目标设备分开记录。华为[本地安装说明](https://developer.huawei.com/consumer/cn/doc/app/agc-help-local-installation-0000002825891543/)另有 [Developer ID 证书](https://developer.huawei.com/consumer/cn/doc/app/hdc-developerid-cert-0000002794640291/)和 [Profile](https://developer.huawei.com/consumer/cn/doc/app/hdc-developerid-profile-0000002765044148/)要求。本地开发包不声明已通过真机安装。
- Navidrome 与下载、转码和入库独立。HAP 不会在本地处理时主动探测下载端口或外部服务器。首次正式发布仍需维护者确认，使用独立 `+harmonyos` 渠道。

## 跨平台边界

保持 `storefront`、`skip_existing_downloads`、`transcode_output` 以及现有转码配置的字段含义。会话、配对码和输入内容不写入偏好。查重凭证保存摘要、字节数和数字后缀，最多 56 条并受 7900 字符上限约束。只在用户选定的输出树内查重。先查预期位置，再在同批一次扫描中按长度筛选，最多索引 1 万个音频文件、每项检查 64 个同长度候选。按 Apple 编号、艺人和标题排列候选，回读完整内容匹配摘要后才跳过。未确认的文件保留，可能生成新副本。

新装采用 Windows 的 `folder_layout=artist_album`、`auto_tag_after_download=false` 和 `skip_existing_downloads=true`。支持 `flat_album` 和 `flat`。已有鸿蒙下载偏好的开发包升级保留原平铺和补空标签行为。补全开关只影响转码副本。已有歌词、文本、AMDL 记录冲突会让新音频另取编号。

[任务接口](task-api.md)只在鸿蒙版新增。共同规则用两个正式标签产生离线样例进行比对。后续若要统一为共享包，应由三个维护端先确认契约，再修改公共代码。此次未变更其他平台的入口、构建、标签或发布流程。
