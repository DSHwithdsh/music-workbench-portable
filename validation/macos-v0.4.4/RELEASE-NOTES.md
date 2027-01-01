# Music 工作台 v0.4.4

## Apple Silicon Mac

- 现在可以在「设置 → 缓存与存储管理」查看占用、调整上限和清理缓存。未完成的下载会保留，清理旧标签备份需要单独确认。
- 从音乐库删除歌曲前，可以核对每个文件的完整路径。确认后歌曲会移入废纸篓，旁边的歌词和封面会保留。
- 修复标签写入中断后无法恢复、归档后找不到备份的问题。重试转码时会保留另行修改的歌词。
- 改进 CUE 分轨和多语言歌词、注释的保留。目标格式无法完整保存时会提示。
- Navidrome 可以补传遗漏的歌词和封面。保存智能歌单前会重新检查歌曲是否符合条件。
- 减少验证码误提示，修复界面偶尔停止刷新及退出卡住的问题。

从 0.4.1 升级后，还能使用智能歌单、同名歌词预览和更新中断恢复。使用 Navidrome 的用户请在「扩展中心」更新组件并重新启用，原连接和队列会保留。

## 下载和安装

**日常使用只需下载 [Apple Silicon 安装包（DMG）](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bmacos/MusicWorkbench-0.4.4-arm64.dmg)。** 打开镜像，把应用拖到「应用程序」或外置盘的可写文件夹，推出镜像后再启动。

- 已安装 0.4.1 的用户可以在「设置 → 软件更新」中点「检查更新」。应用装在外置盘时，升级期间请保持连接，并留出下载和备份空间。
- 使用 Navidrome 时，可在扩展中心下载或手动选择[扩展 1.2.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bmacos/mw-ext-navidrome-1.2.0-macos-arm64.zip)，无需解压。用过 0.4.3 候选版的用户也请换用本次的同名 ZIP。
- 仅在需要配对传歌、备份或重启服务时，才需在服务器所在的 Apple Silicon Mac 上安装[服务器助手 1.0.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bmacos/mw-nd-assistant-1.0.0-macos-arm64.zip)。[查看配对说明](https://github.com/DSHwithdsh/music-workbench-portable/blob/8b82eac4ca455467d22f61ad4fba69803ca0e517/macos-v0.3/tools/navidrome_assistant/README.md)

## 使用提醒

- 主程序和助手使用本地签名，未经 Apple 公证。三个文件均附同名的 `.sha256` 校验文件。[查看安装与校验步骤](https://github.com/DSHwithdsh/music-workbench-portable/blob/8b82eac4ca455467d22f61ad4fba69803ca0e517/macos-v0.3/Mac安装说明.txt)
- 如果刻意把歌词截短到只剩原文开头的一段，请另存一份。重试转码时，程序会将与原文开头完全相同的残缺副本补齐。
- 已在 macOS 15、26、27 上验证安装、转码和界面操作。云端 Mac 的 Docker 引擎未就绪，未在该机完成下载服务部署或真实订阅下载。[查看本次验收记录](https://github.com/DSHwithdsh/music-workbench-portable/blob/078494c735455a48de216e315003ea3e3a46e534/validation/macos-v0.4.4/README.md)
