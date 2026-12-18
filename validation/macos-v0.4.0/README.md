# Mac 0.4.0 对照与验收

本轮只维护 Apple Silicon 版。公共主线为 `7587ffb`，Mac 基线为 [0.3.6](../../docs/macos-0.3.6-validation.md)。Windows 参考范围从 [0.3.6](https://github.com/DSHwithdsh/music-workbench-portable/tree/5db2b4cc3d7e48e2d967c1d273073263369099c8) 到 [0.4.0](https://github.com/DSHwithdsh/music-workbench-portable/tree/b8af10e96116154caad204eae9e91313a370a6b8)。以功能和验证结果核对两套源码。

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
