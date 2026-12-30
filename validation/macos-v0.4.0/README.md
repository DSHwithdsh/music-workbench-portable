# Mac 0.4.0 对照与验收

本轮只维护 Apple Silicon 版。公共主线为 `7587ffb`，Mac 基线为 [0.3.6](../../docs/macos-0.3.6-validation.md)。Windows 参考范围从 [0.3.6](https://github.com/DSHwithdsh/music-workbench-portable/tree/5db2b4cc3d7e48e2d967c1d273073263369099c8) 到 [0.4.0](https://github.com/DSHwithdsh/music-workbench-portable/tree/b8af10e96116154caad204eae9e91313a370a6b8)。以功能和验证结果核对两套源码。

## 0.4.0 构建 400.1

[验收数据和附件摘要](candidate.json)

[构建提交 cf75efc](https://github.com/DSHwithdsh/music-workbench-portable/tree/cf75efc8c2ad00f9d109e027a859b8a2ef5e58b2) · [Actions 构建及安装](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50405282697) · [SMB 复验](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50407199149) · [外置盘升级](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50407202361)

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| MusicWorkbench-0.4.0-arm64.dmg | 145413004 | `8455b935d65b9d281d6e8d77f343a37d2db6845fb3509d16abfa3bf10488f185` |
| mw-ext-navidrome-1.0.0-macos-arm64.zip | 59599 | `b379cbfd0ee008fef903cbc2e35c5d8bd3af8eb23e4dad5b8121b6d9bb4c0b60` |

- macOS 15.8.3 上源程序和打包应用各通过 313 项，零跳过。其中离线子集 153 项，不与完整套件重复计数。已挂载的 DMG 通过七页界面和工具检查。
- [macOS 26.7.3](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50407194571) 验证同一 SHA-256 的已安装 DMG。打包应用 313 项和源码离线子集 153 项通过，零跳过。七页均能切换，窗口没有回调错误。复核了浅色及深色模式的截图，下载按钮的文字和图标可以分辨，扩展页侧栏显示完整。
- macOS 27.0.1 将应用和曲库分别放在 APFS、exFAT 上，四种组合每组通过 313 项，零跳过。两份应用均经过窗口最小化、恢复、正常退出和运行镜像释放检查。0.3.6 原位更新后新窗口启动成功，测试卷可安全推出。
- Docker Desktop 的官方下载摘要、安装签名、ARM64 架构和两份应用的凭据助手检测均通过。托管 Mac 的 Docker 引擎在检测期间未就绪，未在该机完成下载服务部署。服务启动另在临时 Linux ARM64 上使用合成输入和无网络容器验证。
- 测试 PKG 分别在 macOS 15.8.3 全新安装、macOS 27.0.1 与公开 0.3.6 共存。两者都核验了 1061 个条目，WAV 和 Opus 均可播放、暂停、恢复及播完。旧版配置、Info.plist 和运行镜像的摘要未变。
- Navidrome 扩展 39 项及按钮测量 3 项通过。在 macOS 15 和 26 上，未安装和停用两种情况各观察 300 秒。关闭本次测试的普通更新检查后，应用 Python 进程没有发起 DNS 查询、网络连接或启动子进程。
- 两个临时服务器覆盖管理员、普通用户和只读 API 密钥。实测查询试听、手动预览与取消、整张专辑发送、队列暂停和进程中断恢复。模拟下载输入后用真实 fre:ac 输出 FLAC 与 AAC，只把归档成功的 FLAC 自动入库。打包的工作进程能重开钥匙串记录。
- 打包版在已认证的 SMB 挂载点发送 FLAC 和 LRC，确认服务器入库、混合文字歌名检索和同名文件保护。exFAT 断开后保留队列，换入同名新卷时停止写入，挂回原卷后恢复。
- 0.3.6 更新器从已安装的原位置启动候选包，检查窗口确认、设置、音乐和模拟扩展数据。初次读取公开 0.3.6 元数据时托管机遇到 GitHub 403 限流。独立的外置盘复验已重新读取公开元数据，完成取消、重试、摘要和整包检查、升级及安全卸载。原构建的同一任务也已重跑通过，未重新构建 DMG。

[未安装时的扩展中心](extensions-dark.png) · [临时服务器确认入库后的队列](extension-queue-light.png)

## 正式发布后的复验

[正式版](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.0%2Bmacos) · [发行清单](../releases/v0.4.0+macos.json) · [在线更新复验](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50411041908)

- Git 标签定位到构建时的提交。公开的 DMG、可选扩展和两份校验文件，均与验收文件的字节数和 SHA-256 相符。已核对原有 Windows 与旧版 Mac 的发布附件，GitHub 全局 Latest 保持 v0.3.4。
- 在新的临时 Mac 上通过匿名 GitHub API 读取发布内容。0.3.6 的更新代码选中了 Mac 正式版并下载 DMG。已安装的 0.3.6 更新器在 exFAT 原位置启动了 0.4.0。设置、合成音乐和扩展数据标记保留，关闭测试实例后安全推出镜像。
- 0.4.0 检查结果为当前已是最新版。使用应用的扩展下载代码获取 1.0.0 和校验文件，安装后保持未启用。

## 对齐范围

| Windows 参考 | Mac 处理 | 关键入口 |
| --- | --- | --- |
| 0.3.7，`0f504ec`、`b23cf09` | 转码和 CUE 采用歌名，保留曲号标签。重名时按来源及分段识别，复用已验证的旧版成品。已授权的完整歌词优先，QQ 音乐和 LRCLIB 补充。预览片段只用于核对版本。 | `music_core.py`、`freac_engine.py`、`music_organizer.py`、`music_matching.py` |
| 0.3.8，`3c56863` 至 `d2955e5` | Finder 文件与文件夹拖放，CUE 预览，批量内嵌 LRC，独立歌词目录匹配。保留音乐库及转码目录，忽略旧版工具路径。 | `native_tags.m`、`native_forms.m`、`mac_drop.py`、`music_tags.py`、`music_tags_ui.py` |
| 0.3.9 修复，`b51ec2c` | 每次升级独立备份。新版确认启动后才清理经文件清单和摘要核对的更老备份。异常、外来文件或链接保留。 | `native_update.m`、`evidence/verify_update.py` |
| 0.4.0，`3fbfc8e`、`b8af10e` | 独立的 Navidrome 1.0.0 ZIP，安装后另行启用。多连接、只读、检索、试听、手动预览发送、可选的下载后自动入库、暂停与重试。 | `extension_host.py`、`extension_ui.py`、`mac_vault.py`、`extensions/navidrome/` |

文件名均相对 `macos-v0.3` 或其中的 `src`。Mac 版保留 AppKit、Docker Desktop 和 DMG 更新器。凭据由本机钥匙串密钥加密保护。已挂载的共享使用 Finder 中的路径。扩展采用当前用户的权限，独立进程没有额外的系统沙箱。

[两处通用改动的 Windows 复验说明](WINDOWS-FOLLOWUP.md)

## 验收方法

使用 [Mac 构建工作流](../../.github/workflows/build-macos-v02.yml) 手动触发。窗口、播放、编码、安装和更新只在临时运行器上执行。音频均为合成数据，服务器使用回环地址和临时凭据。

- 完整构建选 `runner=macos-15`，检查源代码、冻结应用、挂载镜像、独立扩展、旧版升级和安装。macOS 27 用同一 DMG 验证应用和曲库各自位于 APFS 或挂载的 exFAT 镜像时的四种组合。
- 设置 `glass_only=true` 和 `preview_runner=xcode-27` 或 `macos-26` 可复验原生界面。拖放通过 AppKit 文件 URL 粘贴板驱动，文件选择和确认弹窗使用测试输入。
- 设置 `storage_probe=true` 可验证公开 0.3.6 附件、取消和重试、并发更新、启动失败回滚及多代备份。跨版本演练使用公开 0.3.6 的代码和二进制更新器，以本地 0.4.0 候选文件模拟尚未上线的发布附件。
- 设置 `share_probe=true` 可在一次性 Mac 的回环地址上单独验证 SMB。提供 `launcher_runtime_run` 时下载指定运行的候选包，并核对 DMG 与扩展 ZIP。

## 本轮定位并复验的问题

- 旧版成品可能仍叫「03 - 歌名」。如果来源、CUE 分段、预设和文件摘要都一致，工作台直接复用。另一首同名歌曲不会覆盖它。超长中文名会留出校验记录需要的文件名空间。
- 歌词匹配遇到同名歌曲时核对艺人和版本。未匹配的预览、纯音乐候选、无效编码、已编辑的草稿和已有歌词均有保护用例。
- macOS 26 上原生按钮的渐变色可能跨越采样边界，造成图标位置误报。已按两组颜色区间识别背景，原有间距限制保持不变。窗口缓存缺少侧栏时，对该测试窗口重新截图并核对侧栏和内容区。
- [SMB 原始复现](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50402807099)中，文件 SHA-256 正确，服务器却无法用「Café 乐队」完整检索到歌曲。现在只在原查询为空时按一个词再查一次，要求同一曲库、完整歌名和原有元数据匹配。候选过多或有歧义时仍等待确认。[修复后复验](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50403267557)包含同名冲突保护。
- [接入新目录时的复现](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50403443121)中，服务器收到定向扫描请求后未识别临时测试曲。工作台现在会在同一目录补一次扫描。只对确认接受了首次定向请求的服务器执行，不提高账号权限，不触发全库扫描。
- 更新器会按设计保留新窗口。验收脚本原先在新窗口运行时尝试推出卷，收到资源忙。已按本轮镜像和启动监视进程识别测试实例，在确认启动后结束该实例并等待镜像释放。常规关闭窗口、最小化和恢复另行验收。

## 验收边界

- 安装用的 PKG 在临时 Mac 上由 DMG 内层应用生成，有独立测试标识。面向用户的安装文件为 DMG。
- 外置盘使用真实挂载的 exFAT 磁盘镜像，共享使用只绑定回环地址的 Samba 和临时独立密码库。未操作用户的物理磁盘、个人账号、真实音乐或跨机器 NAS。
- 歌词服务使用受控样本。未使用真实 Apple Music 订阅下载，也未进行人工听感判断。Navidrome 0.65.0 能读取普通 LRC 和 TTML。只有语言后缀的文件已核对复制结果，但该服务器返回零组歌词。
- 使用本地签名，未经 Apple Developer ID 签名和公证。扩展的 SHA-256 固定在应用中。发布后使用同一构建编号复验在线更新时，选择 `storage_probe=true`、`published_probe=true`，在 `launcher_runtime_run` 填写候选包所在的 Actions 运行 ID。
