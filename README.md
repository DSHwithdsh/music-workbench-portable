# Music 工作台

Music 工作台把 AMDL 下载、fre:ac 本地转码、标签与歌词编辑放在同一个中文桌面应用中。本版提供 Windows x64 和 Apple Silicon Mac 两个平台的成品。

## 最新正式版下载 · Windows 0.4.4 / macOS 0.4.4

**旧版检测不到更新，或仍提示「已是最新版本」？请直接下载下方对应的最新版安装，无需逐个版本升级。**

| 系统 | 官方下载 | 安装与升级 |
| --- | --- | --- |
| Windows 10 / 11 x64 | [下载安装版 EXE](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bwindows/MusicWorkbench-0.4.4-Setup-x64.exe) | 退出工作台，运行安装程序。已有安装版请选择原安装目录覆盖升级。 |
| Windows 10 / 11 x64 | [下载便携版 ZIP](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bwindows/MusicWorkbench-0.4.4-Portable-Windows-x64.zip) | 退出工作台，先备份原目录。完整解压到可写目录，运行 MusicWorkbench.exe。确认配置和曲库正常后再处理旧目录。 |
| macOS · Apple Silicon | [下载 DMG](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bmacos/MusicWorkbench-0.4.4-arm64.dmg) | 已安装 0.4.1 可在应用内检查更新。首次安装请把应用拖到「应用程序」或外置盘的可写目录。 |

[Windows 发布说明及附件](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.4%2Bwindows) · [安装版 SHA-256](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bwindows/MusicWorkbench-0.4.4-Setup-x64.exe.sha256) · [便携版 SHA-256](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bwindows/MusicWorkbench-0.4.4-Portable-Windows-x64.zip.sha256) · [macOS 发布说明及附件](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.4%2Bmacos) · [macOS 校验清单](validation/releases/v0.4.4+macos.json) · [历史版本](https://github.com/DSHwithdsh/music-workbench-portable/releases)

## Windows 0.4.4 更新

- 设置页可查看和清理缓存，删除本地歌曲前会列出完整路径，确认后移入回收站。
- 修复标签备份、转码时多语言歌词丢失和同步遗漏歌词与封面的问题。[完整更新说明](CHANGELOG-v0.4.4.md#windows-安装版和便携版)

Navidrome 用户请在「扩展中心」安装或更新[组件 1.2.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bwindows/mw-ext-navidrome-1.2.0-windows-x64.zip)，确认权限后重新启用。原连接和队列会保留，无需重装服务器。[服务器助手 1.0.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bwindows/mw-nd-assistant-1.0.0-windows-x64.zip) 仅配对管理时需要。只用下载、转码和标签功能时无需安装组件。

## macOS 0.4.4 更新

- 在「设置 → 缓存与存储管理」查看占用和清理缓存。删除歌曲前先核对路径，确认后移入废纸篓。
- 修复标签写入中断、归档后找不到备份、多语言歌词丢失和界面停止刷新的问题。升级后还可以使用智能歌单和同名歌词预览。
- 已安装 0.4.1 的用户可在「设置 → 软件更新」点「检查更新」。支持在系统盘和外置盘原位升级，更新期间请保持磁盘连接。

**日常使用只需 [DMG](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bmacos/MusicWorkbench-0.4.4-arm64.dmg)。** 使用 Navidrome 时，请在「扩展中心」更新[扩展 1.2.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bmacos/mw-ext-navidrome-1.2.0-macos-arm64.zip) 并重新启用。用过 0.4.3 候选版也请换用本次的同名 ZIP，原连接和暂停队列会保留。[服务器助手 1.0.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bmacos/mw-nd-assistant-1.0.0-macos-arm64.zip) 仅在需要配对传歌或管理服务器时安装。

[Mac 更新说明](CHANGELOG-v0.4.4.md#apple-silicon-mac) · [安装与恢复](https://github.com/DSHwithdsh/music-workbench-portable/blob/8b82eac4ca455467d22f61ad4fba69803ca0e517/macos-v0.3/Mac安装说明.txt) · [使用指南](https://github.com/DSHwithdsh/music-workbench-portable/blob/8b82eac4ca455467d22f61ad4fba69803ca0e517/macos-v0.3/Mac使用说明.txt) · [助手配对](https://github.com/DSHwithdsh/music-workbench-portable/blob/8b82eac4ca455467d22f61ad4fba69803ca0e517/macos-v0.3/tools/navidrome_assistant/README.md) · [验收记录](validation/macos-v0.4.4/README.md)

## macOS 0.4.1 历史版本

[下载 Apple Silicon 安装包](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.1%2Bmacos/MusicWorkbench-0.4.1-arm64.dmg) · [发布说明和全部附件](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.1%2Bmacos) · [SHA-256 校验清单](validation/releases/v0.4.1+macos.json)

- 日常使用只需 DMG。0.4.0 用户也可以在「设置 → 软件更新」里点「检查更新」。应用在外置盘时，升级期间请保持连接。
- 要使用 Navidrome，在「扩展中心」下载或选择[扩展 1.1.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.1%2Bmacos/mw-ext-navidrome-1.1.0-macos-arm64.zip)。更新后请重新启用，原连接和队列会保留。
- [服务器助手 1.0.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.1%2Bmacos/mw-nd-assistant-1.0.0-macos-arm64.zip) 由服务器所有者按需安装。它支持授权传歌、备份和重启。平时连接曲库无需安装。

[更新内容](CHANGELOG-v0.4.1.md#apple-silicon-mac) · [Mac 安装说明](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/Mac安装说明.txt) · [使用说明](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/Mac使用说明.txt) · [助手配对](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/tools/navidrome_assistant/README.md) · [验收结果](https://github.com/DSHwithdsh/music-workbench-portable/blob/08fa5300a438a01220f88de4fda6853ea8fb7452/validation/macos-v0.4.1/README.md) · [详细数据](validation/macos-v0.4.1/release.json)

## macOS 0.4.0 历史版本

[下载 Apple Silicon DMG](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.0%2Bmacos/MusicWorkbench-0.4.0-arm64.dmg) · [Mac 发布页](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.0%2Bmacos) · [文件大小与 SHA-256](validation/releases/v0.4.0+macos.json)

- 从 0.3.6 升级，在「设置」里检查更新。系统盘和外置盘都可以在原位置升级。更早的版本请手动下载并替换应用。
- 拖入音乐或 CUE 预览，按歌名转码，支持单独的歌词目录和批量内嵌 LRC。
- 普通使用只需 DMG。要连接已有的 Navidrome 服务器，请在「扩展中心」下载并启用组件，也可选择[配套的 ZIP](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.0%2Bmacos/mw-ext-navidrome-1.0.0-macos-arm64.zip)。自动发送 FLAC 默认关闭。

[Mac 更新内容](CHANGELOG-v0.4.0.md#apple-silicon-mac) · [安装说明](https://github.com/DSHwithdsh/music-workbench-portable/blob/cf75efc8c2ad00f9d109e027a859b8a2ef5e58b2/macos-v0.3/Mac安装说明.txt) · [使用说明](https://github.com/DSHwithdsh/music-workbench-portable/blob/cf75efc8c2ad00f9d109e027a859b8a2ef5e58b2/macos-v0.3/Mac使用说明.txt) · [版本对照与验收](validation/macos-v0.4.0/README.md)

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
| Windows x64 | [Windows 0.4.4](https://github.com/DSHwithdsh/music-workbench-portable/tree/07e04e83afe131b0fa3b9ead41e788bbf7e3b865) | [Windows 11 验收](https://github.com/DSHwithdsh/music-workbench-portable/blob/75af1db37f9db2b848c7e681db7d76876f6611d8/validation/windows/v0.4.4-release.json) · [附件与校验值](https://github.com/DSHwithdsh/music-workbench-portable/blob/75af1db37f9db2b848c7e681db7d76876f6611d8/validation/releases/v0.4.4%2Bwindows.json) |
| macOS arm64 | [macOS 0.4.4](https://github.com/DSHwithdsh/music-workbench-portable/tree/8b82eac4ca455467d22f61ad4fba69803ca0e517) | [验收结果](validation/macos-v0.4.4/release.json) |

第三方组件及许可证见[第三方说明](THIRD-PARTY.md)和发行包中的 licenses 目录。
