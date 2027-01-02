# Music 工作台

Music 工作台把 AMDL 下载、fre:ac 本地转码、标签与歌词编辑放在同一个中文桌面应用中。本版提供 Windows x64 和 Apple Silicon Mac 两个平台的成品。

## 最新正式版下载 · Windows 0.4.6 / macOS 0.4.4

**旧版检测不到更新，或仍提示「已是最新版本」？请直接下载下方对应的最新版安装，无需逐个版本升级。**

| 系统 | 官方下载 | 安装与升级 |
| --- | --- | --- |
| Windows 10 / 11 x64 | [下载安装版 EXE](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.6%2Bwindows/MusicWorkbench-0.4.6-Setup-x64.exe) | 退出工作台，运行安装程序。已有安装版请选择原安装目录覆盖升级。 |
| Windows 10 / 11 x64 | [下载便携版 ZIP](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.6%2Bwindows/MusicWorkbench-0.4.6-Portable-Windows-x64.zip) | 退出工作台，先备份原目录。完整解压到可写目录，运行 MusicWorkbench.exe。确认配置和曲库正常后再处理旧目录。 |
| macOS · Apple Silicon | [下载 DMG](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bmacos/MusicWorkbench-0.4.4-arm64.dmg) | 已安装 0.4.1 可在应用内检查更新。首次安装请把应用拖到「应用程序」或外置盘的可写目录。 |

[Windows 发布说明及附件](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.6%2Bwindows) · [安装版 SHA-256](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.6%2Bwindows/MusicWorkbench-0.4.6-Setup-x64.exe.sha256) · [便携版 SHA-256](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.6%2Bwindows/MusicWorkbench-0.4.6-Portable-Windows-x64.zip.sha256) · [Windows 校验清单](validation/releases/v0.4.6+windows.json) · [macOS 发布说明及附件](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.4%2Bmacos) · [macOS 校验清单](validation/releases/v0.4.4+macos.json) · [历史版本](https://github.com/DSHwithdsh/music-workbench-portable/releases)

## Windows 0.4.6 更新

- **局域网发现**　Navidrome 连接弹窗支持自动扫描并填入局域网地址与名称，账号和密码仍手动填写。
- **智能歌单升级**　支持模糊场景联想（无缓存也可匹配）、联网检索与 AI 精选，界面精简为 3 行；保留原加密 AI 配置与特征缓存。
- **单实例与前台唤醒**　重复启动不再打开第二窗口；Navidrome 曲库改为独立非模态窗口，优化全屏游戏切回后的前台 Z 序唤醒。
- **界面简化与模板组合器**　各页补充通俗说明并新增「功能导览」；设置页与「标签与歌词」提供可视化中文命名组合与一键字段拼接。[完整更新说明](CHANGELOG-v0.4.6.md)

Navidrome 用户请在「扩展中心」安装或更新[组件 1.2.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.6%2Bwindows/mw-ext-navidrome-1.2.0-windows-x64.zip)，确认权限后重新启用。原连接和队列会保留，无需重装服务器。[服务器助手 1.0.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.6%2Bwindows/mw-nd-assistant-1.0.0-windows-x64.zip) 仅配对管理时需要。只用下载、转码和标签功能时无需安装组件。

## macOS 0.4.4 更新

- 在「设置 → 缓存与存储管理」查看占用和清理缓存。删除歌曲前先核对路径，确认后移入废纸篓。
- 修复标签写入中断、归档后找不到备份、多语言歌词丢失和界面停止刷新的问题。升级后还可以使用智能歌单和同名歌词预览。
- 已安装 0.4.1 的用户可在「设置 → 软件更新」点「检查更新」。支持在系统盘和外置盘原位升级，更新期间请保持磁盘连接。

**日常使用只需 [DMG](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bmacos/MusicWorkbench-0.4.4-arm64.dmg)。** 使用 Navidrome 时，请在「扩展中心」更新[扩展 1.2.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bmacos/mw-ext-navidrome-1.2.0-macos-arm64.zip) 并重新启用。用过 0.4.3 候选版也请换用本次的同名 ZIP，原连接和暂停队列会保留。[服务器助手 1.0.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bmacos/mw-nd-assistant-1.0.0-macos-arm64.zip) 仅在需要配对传歌或管理服务器时安装。

[Mac 更新说明](CHANGELOG-v0.4.4.md#apple-silicon-mac) · [安装与恢复](https://github.com/DSHwithdsh/music-workbench-portable/blob/8b82eac4ca455467d22f61ad4fba69803ca0e517/macos-v0.3/Mac安装说明.txt) · [使用指南](https://github.com/DSHwithdsh/music-workbench-portable/blob/8b82eac4ca455467d22f61ad4fba69803ca0e517/macos-v0.3/Mac使用说明.txt) · [助手配对](https://github.com/DSHwithdsh/music-workbench-portable/blob/8b82eac4ca455467d22f61ad4fba69803ca0e517/macos-v0.3/tools/navidrome_assistant/README.md) · [验收记录](validation/macos-v0.4.4/README.md)

## 工作台功能

- **本地转码**支持批量转换、整轨 CUE 分轨、编码预设，以及采样率、位深和响度设置。
- **标签与歌词**支持自动匹配、批量编辑、封面管理和同步歌词。写入前可以预览，工作台保留标签备份。
- **音乐库**支持按专辑或曲目浏览、搜索、试听与按标签归档。上述本地功能可独立于下载服务使用。
- **Apple Music 下载**需要用户自己的有效订阅。Windows 使用 WSL1，Mac 使用 Docker Desktop，可从工作台准备本机下载环境。

两端首次启动会显示各自平台的更新内容，同一版本只提醒一次。Windows 下载服务使用 WSL1，Mac 版采用 ad hoc 签名，未经 Apple 公证。

## 源码、构建与验收

[维护交接](HANDOVER.md) · [AI 协作入口](AGENTS.md) · [发布与校验](docs/releasing.md)

复现正式版时，请使用对应平台发布时的源码。

| 平台 | 发布源码 | 验收记录 |
| --- | --- | --- |
| Windows x64 | [Windows 0.4.6](https://github.com/DSHwithdsh/music-workbench-portable/tree/93407973e0020bbcfbe4a723a354ab2ded850565) | [Windows 11 验收](validation/windows/v0.4.6-release.json) · [附件与校验值](validation/releases/v0.4.6+windows.json) |
| macOS arm64 | [macOS 0.4.4](https://github.com/DSHwithdsh/music-workbench-portable/tree/8b82eac4ca455467d22f61ad4fba69803ca0e517) | [验收结果](validation/macos-v0.4.4/release.json) |

第三方组件及许可证见[第三方说明](THIRD-PARTY.md)和发行包中的 licenses 目录。
