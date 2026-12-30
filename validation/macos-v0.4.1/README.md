# macOS 0.4.1 正式版验收

**Apple Silicon · 401.1 · 2026-12-19**　[正式下载](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.1%2Bmacos) · [更新内容](RELEASE-NOTES.md) · [源码 964782a](https://github.com/DSHwithdsh/music-workbench-portable/tree/964782ae665806cb0dba174110fcabdf634b3483) · [文件大小及校验值](../releases/v0.4.1+macos.json) · [详细结果](release.json)

## 正式版文件

请将要用的文件和同名的 `.sha256` 文件放在同一目录，按[安装说明](../../macos-v0.3/Mac安装说明.txt)校验。下表为正式版，文末保留了旧候选版的记录。

| 文件 | 大小（字节） | SHA-256 |
| --- | ---: | --- |
| [主程序 DMG](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.1%2Bmacos/MusicWorkbench-0.4.1-arm64.dmg) | 145,548,329 | `c1ae5a9213ff1d6751eab80919abd53279bfc7e5f2614e142c97054679dfbc13` |
| [扩展 ZIP](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.1%2Bmacos/mw-ext-navidrome-1.1.0-macos-arm64.zip) | 164,493 | `918e77a72152c21e3b09dd9f319da2d9e88120e601f35e645bf39730cc15bf2e` |
| [服务器助手 ZIP](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.1%2Bmacos/mw-nd-assistant-1.0.0-macos-arm64.zip) | 14,737,354 | `d58a7af447319ba7111ee72e32bbf5c00e772f2ab3df498225e26887005c6ac5` |

## 正式版复验

共 5 组 GitHub Actions 运行，最终 13 个任务通过。每项测试按环境单独统计。所有升级、传歌和播放测试均使用临时身份和合成媒体。

| 项目 | 结果 |
| --- | --- |
| [macOS 15.8.3 构建和干净安装](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50498238030) | 源码、打包应用各 313/313。离线子集 153/153。已检查兼容界面、工具版本、FLAC 和 AAC 编码、WAV 与 Opus 播放。 |
| [macOS 26.7.3 兼容性](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50499263395) | 同一 DMG 通过 313/313，离线子集 153/153。原生界面、窗口恢复及扩展停用观察均通过。 |
| [macOS 27.0.1 安装和外置盘](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50498238030/job/155818702209) | 应用与曲库分别放在 APFS 和 exFAT 上，四组各 313/313。退出后监控进程结束，运行镜像卸载。共存测试保留了 0.4.0 应用与设置。 |
| [同批成品联测](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50499260951) | 扩展 1.1.0 与服务器助手 1.0.0 配对、传歌、拒绝同名覆盖、备份、重启及撤销均通过。APFS、exFAT 的升级均保留登录和暂停队列，恢复后只入库一次。 |
| [共享目录](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50499265813) | 在回环 SMB 共享中完成文件传输、双向同步和冲突保护。另验本机文件夹与 SFTP。 |
| 实体 Mac，macOS 27.2.1 | 正式 DMG 的系统盘和外置盘副本各通过 153/153 离线回归和工具自检。从实体 USB exFAT 启动正式助手，向两种卷各上传一份分为 17 块的合成 FLAC。两端摘要一致，重复上传被拒绝，撤销成功。 |
| [发布后公开下载与升级](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50501524540) | 六个文件均从公开链接匿名下载并逐一核对大小和 SHA-256。0.4.0 更新器从公开发布页选中 Mac DMG 并在 exFAT 原位升级。新客户端显示已是最新版。扩展在线安装后默认停用。 |

首次公开版复验在准备临时钥匙串时挂载旧版 0.4.0 运行镜像失败，[该次任务](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50501524540/job/155825738523)尚未执行升级。[第二次](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50501524540/job/155826296265)读取 GitHub 公开的 0.4.0 信息时遇到匿名请求限流。第 3 次使用相同提交和附件完成升级、重启和助手联测。另外用 0.4.0 原更新模块在实体 exFAT 上下载和准备了正式包，核对内外层签名，没有替换本机应用。

已用各标签的原始更新检测代码读取正式发布列表。Mac 0.3.5、0.3.6 和 0.4.0 选中 Mac 0.4.1。Windows 0.4.0 仍选中 Windows 0.4.1。0.3.4 继续使用双端全局 Latest，需要手动下载新版。Windows 仅核对更新选择，未进行 Windows 打包。

主程序和助手使用本地签名，未经 Apple 公证。测试用 PKG 不发行。未使用真实订阅账号、私人音乐、跨设备 NAS 或系统钥匙串交互确认。临时 Mac 已通过 Docker 安装、架构和签名检查，Docker Desktop 引擎未就绪，未在该机部署完整下载服务。ARM64 独立服务在 Linux 上通过合成输入的离线测试。

## 候选版记录

[原始构建](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50418615802) · [历史摘要及复验](candidate.json) · [两项实机修复](LOCAL.md) · [Windows 复验清单](WINDOWS-FOLLOWUP.md)

本轮以 [Mac 0.4.0 正式版](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.0%2Bmacos) 为升级起点，同步共同主线 `4e061c1`，对照 [Windows 0.4.1 正式标签](https://github.com/DSHwithdsh/music-workbench-portable/tree/95dc59f41551221fd5b7d5ae0a5c0f763698c027)。只构建 Apple Silicon 版本。下方记录保留原候选版测试过程和问题来源。请以本文开头的正式版清单为准。

## 实机补测

在 macOS 27.2.1 上，系统盘与 USB 外置盘的四种应用、曲库组合各通过 313/313 项。两份应用都通过窗口焦点和最小化恢复测试。实机测试还发现并修复了独立助手的两个问题。**下表中原助手 ZIP 和配套校验文件不能用于发布。** 当时实机使用了原候选主程序和扩展。正式版已重新构建，请以正式版清单为准。见[实机结果与复验方法](LOCAL.md)。

## 原 GitHub Actions 构建

| 文件 | 字节数 | SHA-256 |
| --- | ---: | --- |
| `MusicWorkbench-0.4.1-arm64.dmg` | 145,540,522 | `a784d7f1482e3ea453a3680709f7378f3b735ff91f0d4aca0fc218c36bb5e9a9` |
| `mw-ext-navidrome-1.1.0-macos-arm64.zip` | 164,493 | `918e77a72152c21e3b09dd9f319da2d9e88120e601f35e645bf39730cc15bf2e` |
| `mw-nd-assistant-1.0.0-macos-arm64.zip` | 14,735,526 | `f077a45ea95a165e651d4369e82018e0f1a18c707263e8ba6c65fa8932ad83b8` |

每个文件都有配套的 `.sha256`。三份成品已核对摘要和文件大小，扩展内的 12 个模块和清单逐一匹配构建源码。主程序不捆绑扩展、服务器或助手。[安装说明](../../macos-v0.3/Mac安装说明.txt) · [使用说明](../../macos-v0.3/Mac使用说明.txt) · [独立助手说明](../../macos-v0.3/tools/navidrome_assistant/README.md)

## 原候选版测试结果

| 环境 | 实测结果 |
| --- | --- |
| [macOS 15.8.3](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50418615802) | 源码、打包应用各通过 313 项，离线子集 153 项，均无失败或跳过。已挂载的 DMG 通过 7 页窗口检查。 |
| [macOS 26.7.3](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50419984478) | 复用同一个 DMG，打包应用通过 313 项，离线子集 153 项。检查 7 页界面、窗口和外观。 |
| [macOS 27.0.1](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50418615802/job/155567321326) | 应用和曲库各自在 APFS 与 exFAT，四组安装位置分别通过 313 项。两种卷上均检查了窗口最小化、恢复、退出和运行镜像释放。 |
| 隔离安装与播放 | macOS 15.8.3 全新安装，macOS 27.0.1 与 0.4.0 共存。对比旧版应用和设置的摘要，均未变动。WAV、Opus 完成播放、暂停、恢复和结束。仅测试时才用内层应用生成独立标识的 PKG。 |
| [旧版原位升级与成品联测](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50419990774) | 0.4.0 公开 DMG 内的更新器在 APFS、exFAT 原位置替换应用并等候新版启动，保留上一版及备份记录、设置、音乐和扩展标记。旧版客户端读取候选源时忽略 Windows 标签。 |
| 扩展与退出 | 39 项扩展回归、20 项 0.4.1 专项和 3 项按钮图像测试通过。macOS 15 和 26 分别在组件未安装、已停用两种状态各观察至少 300 秒，未加载扩展，未发现子进程、DNS 查询、网络连接或 UI 异常。 |

候选版六次验收运行共 16 个任务通过，其中一次因 GitHub 限流重跑。测试数量按环境分别列出，离线子集和不同系统的复测分别统计。

[较早一次 macOS 27 测试](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50417355160/job/155562832657)复制完成后，系统短暂占用安装镜像，弹出返回 16。验收时复用构建脚本已有的有限等待，只对临时目录中的挂载点生效，不强制卸载。该改动只涉及工作流和验收脚本。新成品在 macOS 27 单独复测，结果见上表。

[外置盘复测第一次尝试](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50419990774/job/155567603544)在请求 0.4.0 的公开元数据时收到 GitHub 403 限流，尚未进入安装环节。复测保留匿名访问、版本和摘要检查。比对各次下载的 Actions 压缩包摘要，确认 macOS 26、27、SMB 和外置盘用的是同一批成品。

## 从 1.0.0 升级到 1.1.0

[首次升级测试](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50415208330)中，新进程打开旧记录时一直等候，扩展未能就绪。按 [Apple 钥匙串说明](https://support.apple.com/guide/keychain-access/if-a-trusted-app-asks-for-keychain-access-kyca1331/mac)，应用更新后可能需要再次授权。现在后台启动先检查能否访问原有密钥。如果需要授权，扩展中心会显示操作入口，用户确认前暂停入库。

分别把应用装在 APFS 和 exFAT 卷上。工作台数据保留在系统盘，每种安装位置都验证以下两种情况。

- 第一条测试记录由 0.4.0 创建，仅向旧程序授权。0.4.1 启动时提示需要授权，没有加载连接或改写数据。即使工作进程与界面的权限不同，自动归档也不弹窗或改换目标。界面测试模拟拒绝后点击「授权钥匙串」，确认能重新启动。未在系统授权弹窗中代替用户确认。
- 另建一条随机测试记录，创建时只授权两份已验证的工作台运行程序。用正式 0.4.0 和 1.0.0 ZIP 建立连接，设自动目标，暂停一首合成 FLAC。升级后，旧组件不能继续运行。模拟 ZIP 替换后校验失败，确认旧包恢复。重新安装新 ZIP 并启用，打包的 0.4.1 可以复用原登录、目标和暂停任务，恢复后只入库一份，SHA-256 匹配。

所有迁移测试都在全新的测试钥匙串中进行，未修改任何现有记录的访问权限。

两个临时服务器另测管理员、访客、只读 API 密钥、混合文字检索、试听、断线重试和同名保护。真实 fre:ac 同时生成 FLAC 与 AAC，自动入库只发送 FLAC。模拟拔出 exFAT 后队列保留，拒绝同名的错误卷，原卷恢复后正常入库。

## 本机服务器与助手

- 实际下载、校验 Navidrome 官方 Apple Silicon 包。使用当前用户的 LaunchAgent 从 0.64.2 升级到 0.65.0，并注入一次升级后验证失败，确认旧版、数据库、账号、歌单、收藏、评分、音乐均保留。另测端口占用、首次管理员要求、手动停止状态和拒绝接管外部实例。
- 单独使用同一构建的 DMG、扩展和助手。由打包后的应用进程部署 0.65.0，关闭工作进程后服务仍运行。通过授权的独立助手执行配对、重新连接、上传、重复文件保护、备份、重启、审计和撤销。卸载本机服务保留数据库与音乐。
- 助手只在服务器所有者明确授权后提供对应操作。使用临时证书和一次性配对码验证 TLS 连接、错误指纹拒绝、权限限制、分块校验、脱敏日志和撤销。未开启局域网端口、修改防火墙或测试远程升级。
- 运行方式参考 [Navidrome 的 macOS 安装说明](https://www.navidrome.org/docs/installation/macos/)与 [Apple 的登录服务说明](https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/CreatingLaunchdJobs.html)。数据库备份使用 [Navidrome 的命令行工具](https://www.navidrome.org/docs/usage/admin/cli/)。

## 曲库、同步与界面

- 歌单编辑、收藏、评分、曲库统计和扫描通过。使用本机目录及系统 OpenSSH 的 SFTP 子系统实测双向复制、空标签补全、PCM 核对、多封面和未知字段保留、改名、回收、另存与恢复。预览后发现大量文件消失时，即使只请求同步新增文件也会暂停。
- [SMB 回环测试](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50419987564)使用两个独立的已认证客户端和打包后的应用。双向复制 FLAC 与歌词，保留冲突双方，解除绑定。直接写入 Samba 的底层目录可能绕过缓存通知，测试中的第二次写入使用 SMB 协议。
- [界面与深浅外观](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50418615802)通过真实的 macOS 窗口操作五个标签页。文件选择和确认对话框用脚本代答。单独强制主窗口变暗会与子窗口的浅色按钮冲突，验收改为在测试进程内切换整套外观，并检查按钮内部实际文字与背景的亮度差。
- 另在 [macOS 26](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50421318960) 和 [macOS 27](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50421337846) 用相同的产品源码核对浅色和深色窗口。空表格的视图缓存可能未包含玻璃侧栏，补测仅由 WindowServer 截取这一个测试窗口，检查侧栏与内容区都有实际绘制。提示位于表格正文中央，与表头没有重叠。见 [macOS 26 深色搜索页](discover-window-dark.png)、[macOS 27 浅色搜索页](discover-window-light.png)和[打包版下载与任务页](candidate-gui-queue-dark.png)。
- [曲库与歌单](extension-tools-library.png) · [同步预览](extension-tools-sync.png) · [深色助手窗口](extension-tools-assistant-dark.png)。仅使用合成数据。各轮运行编号和源码提交见 [candidate.json](candidate.json)，追加验收未修改候选产品代码。

## 原候选版云端测试范围

- 使用 GitHub 托管 Apple Silicon 和挂载的磁盘镜像，未在用户的桌面或实体外置盘上运行。SMB、SFTP、服务器和助手使用本机回环。跨设备 NAS、真实局域网地址和其他 Mac 账号的钥匙串提示仍需现场确认。
- 使用合成音频和临时身份，无真实 Apple Music 账号、私人音频或主观听感测试。Navidrome 0.65.0 单独存在语言后缀歌词时可能不返回内容，建议保留一份同名 LRC 或 TTML。
- 已核对 Docker 官方安装文件摘要、签名、架构、命令行和应用内凭据助手。临时 Mac 的 Docker Desktop 引擎未就绪，未在该机验证完整下载服务。ARM64 Linux 独立服务使用合成数据和关闭网络的环境，启动检查通过。详见 [结果清单](candidate.json)。
- 主程序、助手采用本地签名，未使用 Developer ID 或 Apple 公证。已验证真实 0.4.0 公开下载和候选更新。0.4.1 的公开更新结果见本文开头的正式版复验。

## 复验入口

运行 [Mac 工作流](../../.github/workflows/build-macos-v02.yml)。完整构建选 `runner=macos-15`，macOS 27 会继续验证同一份安装包。复用同一批成品时，把原运行号传给 `launcher_runtime_run`，分别选择 `glass_only=true` 与 `preview_runner=macos-26`、`share_probe=true`、`storage_probe=true`。修改扩展源文件后可用 `review_extension=true` 在临时环境中计算候选摘要，复核后再写入主程序。正式构建会拒绝摘要不符的扩展。

公开版升级验证使用同一构建的 `launcher_runtime_run=50498238030`，并设置 `storage_probe=true` 和 `published_probe=true`。需检出上述正式版源码、使用仍在保留期内的 Actions 附件，且本版仍是 Mac 通道的最新正式版。仅在 GitHub 托管的临时 Mac 上运行。
