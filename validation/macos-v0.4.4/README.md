# macOS 0.4.4 候选版验收

**Apple Silicon · 404.1 · 2027-01-01**　[打包源码 8b82eac](https://github.com/DSHwithdsh/music-workbench-portable/tree/8b82eac4ca455467d22f61ad4fba69803ca0e517) · [更新说明](../../CHANGELOG-v0.4.4.md#apple-silicon-mac) · [验收明细](candidate.json)

已同步 [Windows 0.4.4](https://github.com/DSHwithdsh/music-workbench-portable/tree/07e04e83afe131b0fa3b9ead41e788bbf7e3b865) 及[发布后的缓存清理改进](https://github.com/DSHwithdsh/music-workbench-portable/commit/75af1db37f9db2b848c7e681db7d76876f6611d8)。四组 GitHub Actions 的 12 个作业均通过。Mac 正式版仍为 [0.4.1](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.1%2Bmacos)，未修改主分支、Windows 代码或公开更新入口。

## 安装和试用

- 建议使用独立的 Mac 测试账户和测试曲库。同一账户下的应用会共用设置、连接和任务队列。请保留正式版。
- 只需 DMG 即可使用本地功能。Navidrome 用户请从本地安装本版的 1.2.0 ZIP 并重新启用。它和 0.4.3 候选版的扩展同名，校验值不同。服务器助手保持 1.0.0，仅配对管理时需要。
- [安装与恢复](../../macos-v0.3/Mac安装说明.txt) · [使用说明](../../macos-v0.3/Mac使用说明.txt)

[浅色存储设置](gui-smoke-forms-storage-light.png) · [深色存储设置](gui-smoke-forms-storage-dark.png) · [音乐库](gui-smoke-library-native-tracks.png) · [搜索结果](gui-smoke-discover-empty-dark.png) · [任务日志](candidate-gui-queue-dark.png) · [智能歌单](extension-tools-smart-preview.png)

前四张来自 macOS 27 安装测试，任务日志来自 macOS 26，智能歌单来自 macOS 15。使用合成数据。截图中的 128 MB 为测试值，默认缓存上限为 256 MB。

## 验收包

主程序和扩展取自[主程序产物](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53142847109/artifacts/18403057988)，助手取自[扩展验收产物](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53142847109/artifacts/18402288416)。Actions 产物有保留期限，需要登录 GitHub。三个产品和三个同名校验文件都已与 macOS 27 作业的 `release-checksums.json` 逐一核对。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| MusicWorkbench-0.4.4-arm64.dmg | 145,684,173 | `b43ecde3e188e89fb371d43338ecd94dc71621d15fc145151d7d880fe0172ec8` |
| mw-ext-navidrome-1.2.0-macos-arm64.zip | 203,135 | `12fc1612502f52786206e97d258b5d903e06698ff6d34bf4d65c163208e2f80a` |
| mw-nd-assistant-1.0.0-macos-arm64.zip | 14,736,648 | `3ef40b6f000c464b1417c64e0b6026a8705a7eb0e44612bd65010b7d60e20e5e` |

## 验收结果

| 测试环境 | 通过的检查 |
| --- | --- |
| [macOS 15.8.3](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53142847109/job/164564314247) | 源码和打包应用各 366/366，离线 202/202，均无跳过。兼容界面打开 7 个页面。首次启动仅显示 Mac 日志。标签任务退出、关闭服务失败再重试、同目录文件替换和系统废纸篓实测通过。 |
| [macOS 26.7.3](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53144066650/job/164574404742) | 同份应用 366/366，源码离线 202/202。原生界面检查存储上限、空间刷新、一键清理和取消清理备份。搜索提示未遮挡表头，任务日志支持深色外观。 |
| [macOS 27.0.1](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53142847109/job/164568008639) | 应用和曲库放在 APFS 系统盘或 exFAT 测试卷上，4 种组合各 366/366。两处都验证了退出后进程结束、运行镜像释放。 |
| [全新安装](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53142847109/job/164568008708)与[共存安装](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53142847109/job/164568008682) | 从相同 DMG 的内层应用制作独立标识的测试 PKG，两种安装都核对了 1,061 项安装清单和回执。旧版应用信息、运行镜像和测试设置摘要不变。WAV 和 Opus 播放、暂停、继续及结束通过。测试 PKG 不发行。 |
| [APFS](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53142847109/job/164564314247) 和 [exFAT](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53142847109/job/164568008639) 更新 | 使用正式版 0.4.1 自带的更新助手，安装 0.4.4 后重启并保留旧版备份。[外置盘组件升级](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53144064086)也已通过。Navidrome 1.1.0 升至 1.2.0 后需重新授权，原连接、目标和暂停队列保留，恢复后仅入库一次。 |
| [中断恢复](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53142847109/job/164564314082) | 两种文件系统各通过 8 组中断重试。另用实际应用副本验证未完成的更新能阻止启动，按记录恢复旧版后能再次更新。 |
| 实体 Apple Silicon Mac，macOS 27.2.1 | 系统 APFS 和实体 exFAT 各通过 202 项打包后离线测试及工具自检。两边均从 0.4.1 取消、重试并准备同卷更新。用测试程序制造中断，包内更新助手分别恢复原件。全程未在本机开窗或播放。 |

## 双端同步范围

| 功能 | Mac 实现 |
| --- | --- |
| 缓存管理和音乐库删除 | 两端都能调整缓存上限，并保护未完成的下载。Mac 清理时还会识别 exFAT 伴随文件。歌曲移入系统废纸篓前，原生接口会再核对一次文件。 |
| 标签、转码和验证码 | 同步了备份恢复、归档、CUE、歌词与验证码识别修复。Mac 额外保护重试前另行修改的歌词。 |
| Navidrome | 本次改动的智能歌单模块 `nd_mix.py` 与 Windows 正式版逐字节相同。传输、同步和入库保留 Mac 的钥匙串、外置盘与文件名处理。 |
| 播放与更新 | Mac 使用 afplay、FFmpeg 和整包更新助手。Windows 的 MCI、WSL 和 EXE / ZIP 安装代码留在 Windows 分支。Mac 清理缓存时不触碰旧应用备份或更新目录。 |

## 本版重点

- **缓存与标签**　使用真实运行中和已退出的进程验证清理。启动时保留 24 小时内的临时文件。手动清理只提前移除已退出进程的试听文件和有成功记录的下载暂存。两种磁盘各保留 9 个受保护样本。用合成 WAV 检查失效锁回收、标签写入、PCM 不变、归档后重定位备份、原样恢复和清理。
- **标签异常退出**　每个磁盘上各启动 3 个独立测试进程，分别在写入音频后、写入歌词后、最后一次提交前强制结束进程。未提交备份全部保留，恢复时会回收失效锁，原音频和歌词逐字节还原。原先没有歌词文件的曲目也能恢复原状。若检测到用户新改动，恢复会停止，避免覆盖。
- **媒体与歌词**　在实体 Mac 上分别运行 0.4.3 候选版和本版 DMG 的内置工具，各通过 117 项媒体测试。覆盖多语言 ID3、同步歌词、CUE 源文件变化和伴随歌词重试。用 113,400 字节的合成歌词在实体 APFS 和 exFAT 各测 20 种情况，涵盖 LRC 和 TXT，核对复制中断、重试、复制过程中另存或改写文件。若输出歌词仅为原歌词开头的一段且字节完全相同，仍按复制中断补齐，刻意截短的歌词请另存。
- **安装包**　检查了内层运行包中的 903 个文件，核对原生工具架构、签名、默认配置和 Mac 更新说明。未发现已知的用户数据文件，fre:ac 自带的提示音与上一版一致。
- **扩展**　[105 项回归](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53142847109/job/164564314135)覆盖组件、同步、智能歌单和助手。在两台回环测试服务器上验证连接隔离及故障恢复。7 首合成歌曲均保持原样，12 次模拟 AI 请求，预览 3 首后保存并回读 2 首。真实编码 FLAC 和 AAC 后自动入库仅发送 FLAC。[停用和未安装](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53142847109/job/164564314125)各观察 5 分钟，均无工作进程或联网请求。
- **传输**　[回环 SMB](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53144069020)、SFTP 和本机目录均验证同步和冲突保护。配套助手在临时 Mac 上完成配对、传歌、重启、备份及撤销。本机从实体外置盘启动助手，向 APFS 和 exFAT 分别发送 391,427 字节的合成 FLAC，摘要一致，拒绝重复上传。此项用临时密钥和模拟扫描回执。
- **更新来源**　把实际候选文件的名称、大小和摘要加入模拟发布列表，保持全局 Latest 为 Windows 0.4.4。Mac 0.3.4、0.3.5、0.3.6、0.4.0、0.4.1 和 0.4.3 均能找到 Mac 新版，0.4.4 无重复提醒。后四个旧版本还验证了校验失败、取消和重试。Windows 仍选 Windows 版本。公开发布后需复核真实更新源。

## 范围和限制

主程序和助手使用本地签名，未经 Apple 公证。未测试个人订阅下载、付费 AI、真实跨机 NAS、手工确认钥匙串弹窗或实际断电。云端 Mac 已验证 Docker Desktop 安装和凭据助手。临时 Mac 的 Docker 引擎未就绪，未在该机完成下载服务部署。[Linux ARM64 服务](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53142847109/job/164564313925)通过了合成输入的离线启动检查。

[前期构建](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53140614522)暴露了临时路径别名和公开 API 限流问题。[另一次复测](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53141530649/job/164560169844)发现标签任务结束时退出卡住。修复后完整重跑，保留原退出断言。两次已被后续代码取代的中间构建主动停止，均未用于交付。

[macOS 26 第一次调度](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53144066650/job/164568150594)因 GitHub 托管 Apple Silicon 机器容量不足被取消，未运行测试。仅重跑受影响的界面作业，源码、DMG 和验收条件保持一致。

macOS 26 的部分 AppKit 缓存截图会把侧栏和顶栏留白。另行核对了系统合成的完整窗口截图，搜索页和任务页都能显示这两处控件。上面的存储页截图取自 macOS 27。

## 复验

[主构建](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53142847109) · [外置盘更新](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53144064086) · [原生界面](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53144066650) · [SMB](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53144069020)

在仓库根目录运行以下命令可复验同一批产物。若产物已过期或代码有变化，请先执行 `gh workflow run build-macos-v02.yml --ref dev/macos-0.4.4 -f runner=macos-15`，将下方编号换为新构建编号，并核对新文件的摘要。

```sh
ref=dev/macos-0.4.4
workflow=build-macos-v02.yml
run=53142847109
gh workflow run "$workflow" --ref "$ref" -f storage_probe=true -f launcher_runtime_run="$run"
gh workflow run "$workflow" --ref "$ref" -f glass_only=true -f preview_runner=macos-26 -f launcher_runtime_run="$run"
gh workflow run "$workflow" --ref "$ref" -f share_probe=true -f runner=macos-15 -f launcher_runtime_run="$run"
```
