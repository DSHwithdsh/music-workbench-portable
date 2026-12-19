# Music 工作台

Music 工作台把 AMDL 下载、fre:ac 本地转码、标签与歌词编辑放在同一个中文桌面应用中。Windows x64 和 Apple Silicon Mac 使用各自的安装包和更新通道。

接手开发请从 [维护交接](HANDOVER.md) 开始。这里列有两套源码的模块入口、可运行的测试、构建依赖和仍需真机复核的问题。[AI 协作入口](AGENTS.md) · [发布与校验](docs/releasing.md)

## macOS 0.4.1 正式版

[下载 Apple Silicon 安装包](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.1%2Bmacos/MusicWorkbench-0.4.1-arm64.dmg) · [发布说明和全部附件](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.1%2Bmacos) · [SHA-256 校验清单](validation/releases/v0.4.1+macos.json)

- 日常使用只需 DMG。0.4.0 用户也可以在「设置 → 软件更新」里点「检查更新」。应用在外置盘时，升级期间请保持连接。
- 要使用 Navidrome，在「扩展中心」下载或选择[扩展 1.1.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.1%2Bmacos/mw-ext-navidrome-1.1.0-macos-arm64.zip)。更新后请重新启用，原连接和队列会保留。
- [服务器助手 1.0.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.1%2Bmacos/mw-nd-assistant-1.0.0-macos-arm64.zip) 由服务器所有者按需安装。它支持授权传歌、备份和重启。平时连接曲库无需安装。

[更新内容](CHANGELOG-v0.4.1.md#apple-silicon-mac) · [Mac 安装说明](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/Mac安装说明.txt) · [使用说明](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/Mac使用说明.txt) · [助手配对](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/tools/navidrome_assistant/README.md) · [验收结果](validation/macos-v0.4.1/README.md)

## macOS 0.4.0 历史版本

[下载 Apple Silicon DMG](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.0%2Bmacos/MusicWorkbench-0.4.0-arm64.dmg) · [Mac 发布页](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.0%2Bmacos) · [文件大小与 SHA-256](validation/releases/v0.4.0+macos.json)

- 从 0.3.6 升级，在「设置」里检查更新。系统盘和外置盘都可以在原位置升级。更早的版本请手动下载并替换应用。
- 拖入音乐或 CUE 预览，按歌名转码，支持单独的歌词目录和批量内嵌 LRC。
- 普通使用只需 DMG。要连接已有的 Navidrome 服务器，请在「扩展中心」下载并启用组件，也可选择[配套的 ZIP](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.0%2Bmacos/mw-ext-navidrome-1.0.0-macos-arm64.zip)。自动发送 FLAC 默认关闭。

[Mac 更新内容](CHANGELOG-v0.4.0.md#apple-silicon-mac) · [安装说明](https://github.com/DSHwithdsh/music-workbench-portable/blob/cf75efc8c2ad00f9d109e027a859b8a2ef5e58b2/macos-v0.3/Mac安装说明.txt) · [使用说明](https://github.com/DSHwithdsh/music-workbench-portable/blob/cf75efc8c2ad00f9d109e027a859b8a2ef5e58b2/macos-v0.3/Mac使用说明.txt) · [版本对照与验收](validation/macos-v0.4.0/README.md)

## 历史双端版 0.3.4

[双端 0.3.4 发布页](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.3.4) · [更新日志](CHANGELOG-v0.3.4.md) · [文件大小与 SHA-256](validation/releases/v0.3.4.json)

已安装 Mac 0.3.4 首发版（304.1）的用户请手动下载 304.2 并替换应用。版本号相同，更新检查不会再次提醒。

| 平台 | 下载文件 | 使用方式 |
| --- | --- | --- |
| Windows 10 / 11 x64 | [安装程序](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.3.4/MusicWorkbench-0.3.4-Setup-x64.exe) | 运行 EXE，按向导安装或更新。 |
| Windows 10 / 11 x64 | [便携版 ZIP](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.3.4/MusicWorkbench-0.3.4-Portable-Windows-x64.zip) | 完整解压到可写目录，双击 MusicWorkbench.exe。 |
| macOS / Apple Silicon | [0.3.4 DMG](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.3.4/MusicWorkbench-0.3.4-arm64.dmg) | 打开 DMG，将 MusicWorkbench.app 拖到应用程序目录或外置盘。 |

Windows 安装和升级方式见[使用说明](使用说明.md)。Mac 的安装步骤、服务准备和日常操作见 [Mac 安装说明](macos-v0.3/Mac安装说明.txt)和 [Mac 使用说明](macos-v0.3/Mac使用说明.txt)。

## 工作台功能

- **本地转码**支持批量转换、整轨 CUE 分轨、编码预设，以及采样率、位深和响度设置。
- **标签与歌词**支持自动匹配、批量编辑、封面管理和同步歌词。写入前可以预览，工作台保留标签备份。
- **音乐库**支持按专辑或曲目浏览、搜索、试听与按标签归档。上述本地功能可独立于下载服务使用。
- **Apple Music 下载**需要用户自己的有效订阅。Windows 使用 WSL1，Mac 使用 Docker Desktop，可从工作台准备本机下载环境。

两端首次启动会显示各自平台的更新内容，同一版本只提醒一次。Windows 下载服务使用 WSL1，Mac 版采用 ad hoc 签名，未经 Apple 公证。

## 双端 0.3.4 的源码、构建与验收

| 平台 | 源码与构建 | 验收记录 |
| --- | --- | --- |
| Windows x64 | [工作台源码](src)、[重建指南](packaging/windows/README.md)、[构建输入摘要](BUILD-INFO.json) | [Windows 11 真机](validation/windows/v0.3.4-desktop.md) · [正式构建](validation/v0.3.4.json) |
| macOS arm64 | [Mac 源码和构建入口](macos-v0.3)、[GitHub Actions 工作流](.github/workflows/build-macos-v02.yml) | [macOS 15 和 27 复验](validation/macos-v0.3.4/UNIFIED.md) |

Windows 0.3.4 真机验收覆盖 Windows 11 x64。Windows 10 未纳入测试。Mac 已在 Apple Silicon 上验证 macOS 15 与 27、原生界面，以及 APFS 与 exFAT 卷的四种组合。

第三方组件及许可证见[第三方说明](THIRD-PARTY.md)和发行包中的 licenses 目录。
