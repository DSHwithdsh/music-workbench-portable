# Music 工作台维护交接

## macOS 0.4.4 已发布

[正式版](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.4%2Bmacos) · [打包源码 8b82eac](https://github.com/DSHwithdsh/music-workbench-portable/tree/8b82eac4ca455467d22f61ad4fba69803ca0e517) · [六个附件及 SHA-256](validation/releases/v0.4.4+macos.json) · [验收记录](validation/macos-v0.4.4/README.md) · [本版更新](CHANGELOG-v0.4.4.md#apple-silicon-mac)

- Apple Silicon 构建号 404.1。以 [dev/macos-0.4.4](https://github.com/DSHwithdsh/music-workbench-portable/tree/dev/macos-0.4.4) 接手，包含主线 `b153968` 和 0.4.3 的 Mac 改动。使用[构建 53142847109](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53142847109)的 DMG、扩展和助手。正式标签 `v0.4.4+macos` 指向构建提交。发布索引和验收文档随后归档。Mac 与 Windows 分平台发布，保留 `v0.4.4+windows` 为全局 Latest。
- 0.4.1 用户可直接升级。使用 Navidrome 时，请更新组件并重新启用。组件仍为 1.2.0，和 0.4.3 候选版的同名 ZIP 校验值不同。服务器助手仍为 1.0.0。[安装与恢复](https://github.com/DSHwithdsh/music-workbench-portable/blob/8b82eac4ca455467d22f61ad4fba69803ca0e517/macos-v0.3/Mac安装说明.txt) · [使用说明](https://github.com/DSHwithdsh/music-workbench-portable/blob/8b82eac4ca455467d22f61ad4fba69803ca0e517/macos-v0.3/Mac使用说明.txt) · [助手配对](https://github.com/DSHwithdsh/music-workbench-portable/blob/8b82eac4ca455467d22f61ad4fba69803ca0e517/macos-v0.3/tools/navidrome_assistant/README.md)
- 发布后匿名读取了全部六个附件并核对大小和摘要。用真实发布列表验证 7 个 Mac 和 10 个 Windows 版本的更新选择。旧 Mac 选择 DMG，旧 Windows 选择 Windows 发布页，两端 0.4.4 均无重复提示。
- [公开版升级复验](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53158730048/job/164621034398)使用 0.4.1 原更新器从 GitHub 下载正式 DMG，在外置 exFAT 测试卷原位替换、重启并保留旧应用、音乐和设置。组件与服务器助手来自同一批构建。
- 本次同步存储管理、废纸篓、标签恢复、归档、CUE、歌词、验证码和 Navidrome 修复。对照 [Windows 0.4.4](https://github.com/DSHwithdsh/music-workbench-portable/tree/07e04e83afe131b0fa3b9ead41e788bbf7e3b865) 及[发布后改动](https://github.com/DSHwithdsh/music-workbench-portable/commit/75af1db37f9db2b848c7e681db7d76876f6611d8)。手动清理近期暂存文件需要确认进程已退出，下载还需有成功记录。自动清理保留最近 24 小时的临时目录。清理缓存不会触碰升级备份。
- 主程序和助手未经 Apple 公证。云端 Mac 的 Docker Desktop 和凭据助手检查通过，Docker 引擎未就绪。Linux ARM64 服务离线启动通过。真实订阅、跨机 NAS、付费 AI 和用户手动确认钥匙串仍需独立验证。
- 直接运行源码时，旧的 `libWorkbenchGlass.dylib` 没有废纸篓接口。可在独立开发目录的 `macos-v0.3` 下用 `python -c 'from build_macos import build_glass_bridge; build_glass_bridge()'` 重新编译。正式 DMG 已包含新版原生库。
- 退出时继续接收标签任务的完成事件，同时禁止新任务。服务关闭失败后必须能重试，标签、曲库和存储管理仍保持可用。回归入口为 `test_mac_exit.ExitWindowTests`。

### 下次同步时请 Windows 维护者复核

同一首歌转码后修改输出目录中的 LRC，再运行相同任务。若回执已有 `sidecars`，只比较摘要后直接替换会覆盖用户改动。本次在 Mac 的 `music_core._verify_sidecars` 增加了前缀检查和重试保护，见 `test_pipeline.SidecarRetryTests`。如果文件只是原歌词开头的一部分且每个字节都相同，仍会按中断副本补齐。Windows 源码有相同的原逻辑，未在 Windows 实机验证此场景。

## macOS 0.4.3 候选版历史记录

- 分支 `dev/macos-0.4.3` 从主线 `b153968` 和上一版 Mac 交接 `08fa530` 合并。Mac 0.4.1 直接升级到 0.4.3。版本号 0.4.3，构建号 403.1，Navidrome 1.2.0，服务器助手仍为 1.0.0。
- 对照 Windows 发布源码 `7f6f172`。复用智能歌单、按操作取消、同步和传歌逻辑。Mac 保留钥匙串、单地址监听、外置盘和 AppKit 适配。仅使用 Mac 工作流，Windows 代码与正式标签保持原样。
- [候选版验收及截图](validation/macos-v0.4.3/README.md) · [文件摘要及运行编号](validation/macos-v0.4.3/candidate.json) · [更新内容](CHANGELOG-v0.4.3.md#apple-silicon-mac) · [使用说明](macos-v0.3/Mac使用说明.txt)。
- [构建 52789958699](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52789958699) 使用提交 `18a29d6`。从同一轮构建取 DMG、两个 ZIP 和三个校验文件。助手在扩展验收产物的 `assistant` 目录中。[同批联测](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52806418664)已核对配对传歌、备份、移除和外置盘升级。带本地标记的[早期构建](validation/macos-v0.4.3/LOCAL.md)仅供对照。
- 发布时按[平台发布交接](docs/releasing.md)复核公开源。当前模拟更新列表已覆盖 0.3.5、0.3.6、0.4.0、0.4.1 及本版。测试使用合成数据和临时钥匙串，正式发布前不要把开发包当作在线更新源。
- 0.4.1 升级到 0.4.3 仍使用旧版助手。新助手会在更新前保存两版文件摘要，恢复说明见[Mac 安装说明](macos-v0.3/Mac安装说明.txt)。未获发布指令前保持现有标签和正式附件不变。

## Windows x64 0.4.3 历史记录

[Windows 正式版](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.3%2Bwindows) · [源码 7f6f172](https://github.com/DSHwithdsh/music-workbench-portable/tree/7f6f172872cb794e7b132b0cdf08f2689b1fd51c) · [更新说明](CHANGELOG-v0.4.3.md) · [八个附件与校验值](validation/releases/v0.4.3+windows.json) · [验收记录](validation/windows/v0.4.3-release.json)

- 从 [dev/windows-0.4.3](https://github.com/DSHwithdsh/music-workbench-portable/tree/dev/windows-0.4.3) 接手 Windows 代码。默认分支保留双端索引，复现发行包请检出标签 `v0.4.3+windows`。升级后按需安装 Navidrome 1.2.0 并确认重新启用，服务器助手继续使用 1.0.0。
- [智能歌单](https://github.com/DSHwithdsh/music-workbench-portable/blob/7f6f172872cb794e7b132b0cdf08f2689b1fd51c/docs/windows-smart-playlists.md) 默认只用已有标签。自动补全能保留仅含译文或同步帧的内嵌歌词，同名 LRC 逐首选择。同步提交前检查两侧曲库，配对助手传输 FLAC 时正确传递取消事件。跨平台回归请对照 [cebe026](https://github.com/DSHwithdsh/music-workbench-portable/commit/cebe026) 和 [32ddba7](https://github.com/DSHwithdsh/music-workbench-portable/commit/32ddba7)。
- [更新恢复](https://github.com/DSHwithdsh/music-workbench-portable/blob/7f6f172872cb794e7b132b0cdf08f2689b1fd51c/validation/windows/update-backup.md) 以旧、新清单及备份恢复。若更新中断，不要手动移除锁文件、未完成标记和备份。旧客户端无法检测更新时，直接从 [首页](README.md) 下载对应 Windows 包。
- [Windows 安装升级实测](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50926357078) · [托管服务器部署和回滚](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50926555666) · [构建说明](https://github.com/DSHwithdsh/music-workbench-portable/blob/7f6f172872cb794e7b132b0cdf08f2689b1fd51c/packaging/windows/README.md)。未使用真实账号、付费 AI 接口或用户数据，双机局域网及实际 WSL 会话仍需独立验收。

## Windows x64 0.4.2 历史记录

[Windows 正式版](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.2%2Bwindows) · [源码 c819e7d](https://github.com/DSHwithdsh/music-workbench-portable/tree/c819e7dcb18922ed9f861d7767334874656d5caf) · [更新说明](CHANGELOG-v0.4.2.md) · [八个附件与校验值](validation/releases/v0.4.2+windows.json) · [验收记录](validation/windows/v0.4.2-release.json)

- Windows 接手分支为 [dev/windows-0.4.2](https://github.com/DSHwithdsh/music-workbench-portable/tree/dev/windows-0.4.2)。桌面端 src/extension_tools_ui.py 异步读取专用网络 IPv4，按服务端口生成可复制地址。保留本机回环连接，不改变服务、防火墙或权限。可选组件 1.1.0、助手 1.0.0 沿用原版。
- 回归入口为 validation/windows/test_lan_ui.py。仍需在部署主机与同子网第二台设备之间实测，尤其是多网卡和切换网络后的刷新。
- Windows 0.4.2 曾为全局 Latest。当前版本请见[项目首页](README.md)。

## macOS 0.4.1 历史记录

[正式版](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.1%2Bmacos) · [源码 964782a](https://github.com/DSHwithdsh/music-workbench-portable/tree/964782ae665806cb0dba174110fcabdf634b3483) · [六个附件及 SHA-256](validation/releases/v0.4.1+macos.json) · [验收记录](validation/macos-v0.4.1/release.json)

- Apple Silicon，构建号 401.1。仅发布主程序 DMG、可选的 Navidrome 扩展 1.1.0、服务器助手 1.0.0 和三个校验文件。Windows 发布和全局 Latest 未变。
- [正式构建](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50498238030)修复了助手无法启动和部分 exFAT 卷上传失败。请勿使用构建 50418615802 的旧助手。助手单独下载，不随主程序安装。
- [公开版复验](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50501524540)使用 0.4.0 原版更新器在 exFAT 上升级并重启。原设置、音乐、备份、扩展连接及暂停队列保留。新组件安装后需重新启用，必要时由用户确认钥匙串授权。
- 回看 0.4.1 可从 [dev/macos-0.4.1](https://github.com/DSHwithdsh/music-workbench-portable/tree/dev/macos-0.4.1) 接手。[使用说明](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/Mac使用说明.txt) · [服务器助手](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/tools/navidrome_assistant/README.md) · [Windows 复验清单](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/validation/macos-v0.4.1/WINDOWS-FOLLOWUP.md)

- `macos-v0.3/src/extension_host.py` 固定扩展摘要。组件变更须先复核并计算新摘要，再构建主程序。`extension_tools_ui.py` 负责本机部署、歌单、同步、回收和配对界面。升级到新组件时不沿用旧权限，需重新启用，连接、队列及原自动目标保留。
- 更新后，若系统需要重新授权，扩展中心会显示「授权钥匙串」。用户确认前保留原连接和队列，暂停自动入库。请保留原 Mac 用户、钥匙串和工作台数据目录。
- `macos-v0.3/extensions/navidrome` 下的 `nd_release`、`nd_deploy`、`nd_service` 管理 Apple Silicon 版官方服务和当前用户的 LaunchAgent。`nd_manage` 处理歌单等曲库操作，`nd_sync`、`nd_trees`、`nd_sftp` 处理双向同步，`nd_remote` 连接独立助手。助手由 `build_assistant.py` 单独打包。不要把安装包、助手或用户运行记录放进 DMG。

## macOS 0.4.0 已发布

- 共同主线为 `7587ffb`。沿用 Mac 0.3.6 交接点 `20accba` 及其已验收的 Apple Silicon 包，逐项核对 Windows 0.3.6 至 `v0.4.0+windows` 的通用改动。Windows 根目录代码、工作流和发布均保持原样。
- 应用为 0.4.0，构建号 400.1。对应的可选扩展为 Navidrome 1.0.0。只连接已有服务器，默认不安装、不启用、不发送音乐。未移植更高版本的功能。
- 应用代码在 `macos-v0.3/src`。扩展实现在 `macos-v0.3/extensions/navidrome`，随包只提供宿主。Mac 钥匙串保存本机密钥。队列按连接隔离，自动目标在下载开始时确定。变更扩展源码后先核对差异，再用 `build_extension.py --output build/extension --refresh-pin` 更新宿主中的摘要。常规构建遇到摘要不符会停止。
- 运行 `build-macos-v02.yml` 时，完整验收选择 `macos-15`，下游在 macOS 27 安装同一 DMG。界面、播放、磁盘和服务测试全部使用临时运行器与合成数据。验收过程见 [Mac 0.4.0 记录](validation/macos-v0.4.0/README.md)。
- Windows 0.4.0 与 0.4.1 的两个相关模块各自在两个标签间保持相同。Mac 增加了混合文字曲名检索和验证目录时的有限重试，详细复现及移植范围见 [Windows 复验说明](validation/macos-v0.4.0/WINDOWS-FOLLOWUP.md)。本分支未改动 Windows 源码。
- [v0.4.0+macos 正式版](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.0%2Bmacos) 来自构建提交 `cf75efc`。开发分支 `dev/macos-0.4.0` 另存[四个附件及校验记录](validation/releases/v0.4.0+macos.json)。[发布后复验](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50411041908)已用 0.3.6 客户端的更新代码和正式版更新器从公开发布页升级到 0.4.0。Windows 附件和全局 Latest 保持不变。

## Windows x64 0.4.1 已发布

[正式发布页](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.1%2Bwindows) · [更新日志](CHANGELOG-v0.4.1.md) · [8 个公开附件及 SHA-256](validation/releases/v0.4.1+windows.json) · [验收记录与待测项](validation/windows/v0.4.1-release.json)

**历史 Windows 0.4.1 基线**　从 [dev/windows-0.4.1](https://github.com/DSHwithdsh/music-workbench-portable/tree/dev/windows-0.4.1) 查看完整实现，复现发布包请检出 [95dc59f](https://github.com/DSHwithdsh/music-workbench-portable/tree/95dc59f41551221fd5b7d5ae0a5c0f763698c027) 或标签 `v0.4.1+windows`。本次向 main 同步交接资料，应用代码仍在平台分支。分平台发布。当时全局 Latest 切换至 Windows 0.4.1，便于旧 Windows 客户端发现更新。双端下载入口见 [首页](README.md)。

- **安装与更新**　0.4.0 可在「设置 → 检查更新」升级。Navidrome 组件 1.1.0 单独下载，旧用户需在扩展中心更新并重新启用，保留连接、凭据、暂停队列和自动入库目标。主程序不捆绑服务器或助手。
- **M2 本机部署与管理**　扩展中心 → 本机服务器。使用 Navidrome 官方 x64 MSI，初始版本 0.65.0。先在回环地址创建管理员，再按需开放专用网络的本地子网。仅维护向导在本机部署且所有权核验通过的服务，支持备份、升级及失败回滚。手动安装、导入和远端实例均不接管。曲库、歌单、收藏、评分和扫描使用 OpenSubsonic。
- **M3 双向同步**　本地目录、SMB 或 SFTP 先比较再确认，默认只报告删除。保留冲突文件，补空标签时校验音频，支持回收恢复。消失文件超过 20 个或基线的 10% 时暂停写入。
- **M4 可选服务器助手 1.0.0**　[独立安装及授权说明](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/tools/navidrome_assistant/README.md)。按需配对、查看容量与脱敏日志、发送 FLAC、备份或重启，不支持远程升级。工作台关闭即退出桌面组件，独立 Windows 服务继续运行。

**代码入口**　[桌面端](https://github.com/DSHwithdsh/music-workbench-portable/tree/95dc59f41551221fd5b7d5ae0a5c0f763698c027/src) 的 `extension_host.py` 固定组件摘要，`extension_tools_ui.py` 负责管理界面。[扩展源码](https://github.com/DSHwithdsh/music-workbench-portable/tree/95dc59f41551221fd5b7d5ae0a5c0f763698c027/extensions/navidrome) 中 `nd_deploy`、`nd_release`、`nd_service` 处理部署与升级，`nd_manage`、`nd_sync`、`nd_sftp`、`nd_remote` 处理管理、同步和助手连接。修改扩展后先审查差异，再运行 `python packaging/windows/build_extension.py --output build/extensions --refresh-pin` 并重建两种主程序。助手使用独立的 `packaging/windows/build_assistant.py`。

**验证边界**　[服务部署与回滚](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50165266226)和[安装升级与组件联测](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50166063966)在临时 Windows Server 2025 通过。后续优先补测 Windows 11 普通用户 UAC、Mac mini 跨机共享与独立助手实机授权。回环 SMB 通过，早期 Windows 11 上的 WinError 65 仍需跨机复核。

## 双端 0.3.4

Windows 真机修复合入 `fc5e30b`，基于 `a6d79b3` 和 [Windows 11 复验](validation/windows/v0.3.4-desktop.md)。WSL 查询被拒绝时只提示检查权限。Windows 10 不在本轮验收范围内。正式安装器使用仓库中的原始 AppId，不分发独立 ID 的测试安装器。

Mac 首次发行采用 `b7c1ada`，见[原始文件摘要](validation/releases/v0.3.4-mac-initial.json)和[初次验收](validation/macos-v0.3.4/RELEASE-CHECK.md)。后续提交 `5dd0f07` 和 `63a99b7` 修正空列表、原生日志和更新说明。[双端更新](CHANGELOG-v0.3.4.md)按系统分节，打包前须检查平台筛选结果。两端版本均为 0.3.4，先前安装同版本的 Mac 用户需手动替换应用。

[正式构建 b50f833](https://github.com/DSHwithdsh/music-workbench-portable/tree/b50f8337f05196c74ff8957ee0d885f462d31b85) · [双端验收](validation/v0.3.4.json) · [Mac 304.2 复验](validation/macos-v0.3.4/UNIFIED.md) · [发行清单](validation/releases/v0.3.4.json)

## 下版协作

双方以 `main` 为共同起点，先同步通用逻辑和对应回归用例，再由各端独立打包。Windows 端负责 Windows 流程与专属发布，Mac mini 只负责 Mac 流程与专属发布。详细步骤和更新兼容性见[发布手册](docs/releasing.md)。

## 原始 macOS 交接快照（8d95f8a，以下状态仅供追溯）

基于 `ae97f3d`，分支 `dev/macos-0.3.4`，Windows 保持原版。先读[用户可见变化](CHANGELOG-v0.3.4.md)、[回归对照](validation/macos-v0.3.4/AUDIT-TRACE.md)和[构建及复验步骤](validation/macos-v0.3.4/README.md)。其中 `build/local-candidates/` 下的链接仅指构建机产物，不随 Git 克隆；新构建须使用自己的摘要及报告。

- 发现页多选与焦点：`native_discover.m` 发出 `ids` 与 `focus`，`src/mac_native_discover.py` 验证条目，独立工具栏动作忽略旧选区。任务准备、失败恢复及取消见 `src/apple_music_ui.py`、`src/music_app.py` 和 `src/music_core.py`（均在 `macos-v0.3` 下）。
- 在已准备 Mac 依赖的 `macos-v0.3` 下运行 `w=$(mktemp -d) && MUSIC_WORKBENCH_ROOT="$w/state" .venv/bin/python -B src/mac_entry.py --offline-self-test "$w/report.json"`。本地源码、冻结版、镜像与 exFAT 副本均通过同一批 140 项。PKG 展开与 ZIP 比对 814 项一致，非实装。
- 额外媒体联测限制子进程仅运行随包 FFmpeg，42 项中 40 项通过、2 项失败；其中标签回执测试请求 FLAC/AAC 转码。需在专用机开放正常 fre:ac 路径复测并确认原因，不视作完整媒体验收通过。
- 下一步：补齐原始 P0/P1/P2 清单逐条核对，按[桌面验收](validation/macos-v0.3.4/DESKTOP-ACCEPTANCE.md)和[安装验收](validation/macos-v0.3.4/INSTALL-ACCEPTANCE.md)检查独立图形会话、旧系统回退及 0.3.3 共存。暂不打正式标签。

当前正式版的源代码由 `v0.3.4` 标识。该标签已从首次 Mac 构建更新至双端代码。已有克隆须先核对本地标签指向，避免误用旧二进制和旧摘要。

## 从一份新克隆开始

```sh
git clone https://github.com/DSHwithdsh/music-workbench-portable.git
cd music-workbench-portable
git switch -c feature/your-change
```

普通克隆使用 `main`。要单独检出某一版发行源码，在新克隆中运行 `git switch --detach v0.3.4`。排查时先记下系统、架构、应用版本、安装位置及复现步骤，使下一位维护者可以在相同条件下验证。

| 开发任务 | 生产入口与代码 | 回归与判断依据 |
| --- | --- | --- |
| 桌面导航、搜索、任务队列 | Windows 的 [apple_music_ui.py](src/apple_music_ui.py)、[music_app.py](src/music_app.py)；Mac 有同名控制器，另有 [mac_glass.py](macos-v0.3/src/mac_glass.py) 与 AppKit | 搜索、选中、跨页发送和任务日志可走完整 UI；Mac 在 [正式截图与报告](validation/macos-v0.3.4/UNIFIED.md) 对照深浅色及控件状态 |
| 下载与归档 | [music_catalog.py](src/music_catalog.py) 解析目录；[music_core.py](src/music_core.py) 的 `Pipeline` 处理下载、转码、校验和发布；[music_organizer.py](src/music_organizer.py) 管理命名、冲突和同名附属文件 | [流水线测试](src/test_pipeline.py)、[工作流测试](src/test_v030_workflows.py)，Mac 副本位于 [Mac 源码目录](macos-v0.3/src) |
| 本地转码、DSP、CUE | [freac_engine.py](src/freac_engine.py)；Mac 编码器及工具路径见 [mac_runtime.py](macos-v0.3/src/mac_runtime.py) | [编码器测试](src/test_freac_engine.py)，使用合成音频验证采样率、格式和分轨 |
| 标签、封面和歌词 | [music_matching.py](src/music_matching.py) 查候选；[music_tags.py](src/music_tags.py) 读写并备份；[music_tags_ui.py](src/music_tags_ui.py) 和 [Mac 原生标签视图](macos-v0.3/src/mac_native_tags.py) 处理用户操作 | [标签事务](src/test_music_tags.py) 和工作流测试覆盖逐字段补空、封面、音频校验和冲突 |
| 本地音乐库 | [music_library.py](src/music_library.py)、[music_library_ui.py](src/music_library_ui.py)；Mac 网格与表格见 [native_library.m](macos-v0.3/native_library.m) | [音乐库测试](src/test_music_library.py)、[Mac 界面验收](macos-v0.3/src/mac_ui_acceptance.py) |
| 下载服务与登录 | Windows 用 [service_manager.py](src/service_manager.py)、[credentials_store.py](src/credentials_store.py)；Mac 用 [mac_service.py](macos-v0.3/src/mac_service.py)、[mac_docker_setup.py](macos-v0.3/src/mac_docker_setup.py) | [Windows 冻结版登录测试](validation/windows_login/README.md) 使用合成输入；Mac 有 [ARM 离线服务验收](macos-v0.3/verify_service_arm64.py) |
| Mac 安装、窗口和退出 | [launcher.m](macos-v0.3/launcher.m) 挂载随包运行环境及转发复开；[mac_stability.py](macos-v0.3/src/mac_stability.py) 恢复窗口 | [真实安装与退出测试](macos-v0.3/verify_mac_storage.py) 验证恢复同一窗口、独立诊断及运行映像卸载 |
| 更新及版本日志 | 两平台均有 `app_updater.py`、`release_notice.py`。Mac 更新检查从 Release 选择 ARM DMG | [当前更新日志](CHANGELOG-v0.3.4.md)、[更新提示测试](src/test_release_notice.py)、[Mac 更新测试](macos-v0.3/src/test_app_updater.py) |

## 构建、证据与外部输入

- **Windows x64** 使用 CPython 3.14、Tk、PyInstaller、Mutagen 与 Inno Setup。从已发布的 v0.2.0 便携 ZIP 中按 SHA-256 恢复固定工具和服务资源。[Windows 重建指南](packaging/windows/README.md)含 ZIP、EXE 和升级验收命令。需要追溯 WSL1 镜像的组成时，参见[原始镜像配方](packaging/legacy-rootfs/README.md)。[v0.3.4 安装与升级验收](validation/v0.3.4.json)
- **Apple Silicon Mac** 在原生 ARM 环境使用 Python、Tk、Clang 与 PyInstaller。构建脚本从 v0.2.1 BuildKit 恢复固定原生输入并检查哈希，使用 Homebrew 准备宿主工具。Mac 工作流支持独立 UI、外置卷、服务和完整 DMG 验收。[本机构建入口](macos-v0.3/在Mac上构建.command) · [Actions 配方](.github/workflows/build-macos-v02.yml) · [最终安装报告](macos-v0.3/BUILD-STATUS.json)
- **交付追溯** 用 [版本发布手册](docs/releasing.md) 核对从源码、Actions 构建、安装文件到公开下载的对应关系。维护者可以从自己机器匿名核验公开资产。[v0.3.4 公开文件清单](validation/releases/v0.3.4.json)
- **历史资料** 从 [25 项开发任务及返工的技术记录](docs/history/README.md) 查找原设计、修订原因和对应测试。[早期集成笔记](docs/integration-notes.md)与[组件调试经验](docs/component-notes.md)记录了单工具的行为。`packaging/v0.2-local/`、`macos-v0.2/` 保存早期实现。

## 已知限制

Windows 11 已验证 WSL1 部署与恢复已有会话，标准安装和卸载使用独立注册 ID。Windows 10 不在验收范围。Mac 使用云端 Apple Silicon 和挂载的 exFAT 卷，未做实体双屏拖动、人工听音或真实账号在线下载。旧版手柄失焦问题见 [#2](https://github.com/DSHwithdsh/music-workbench-portable/issues/2)，本次未宣称修复。
