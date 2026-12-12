# Music 工作台

Music 工作台把 AMDL 下载、fre:ac 本地转码、标签与歌词编辑放在同一个中文桌面应用中。本版提供 Windows x64 和 Apple Silicon Mac 两个平台的成品。

接手开发请从 [维护交接](HANDOVER.md) 开始。这里列有两套源码的模块入口、可运行的测试、构建依赖和仍需真机复核的问题。[AI 协作入口](AGENTS.md) · [发布与校验](docs/releasing.md)

## 下载与安装

[Mac 0.3.4 正式版](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.3.4) 已发布，见[更新日志](CHANGELOG-v0.3.4.md)和[公开附件校验记录](validation/releases/v0.3.4.json)。Windows 仍为 0.3.3。两端共用 Latest，Mac 用户暂请通过下方链接手动更新。

| 平台 | 下载文件 | 使用方式 |
| --- | --- | --- |
| Windows 10 / 11 x64 | [安装程序](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.3.3/MusicWorkbench-0.3.3-Setup-x64.exe) | 运行 EXE，按向导安装或更新。 |
| Windows 10 / 11 x64 | [便携版 ZIP](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.3.3/MusicWorkbench-0.3.3-Portable-Windows-x64.zip) | 完整解压到可写目录，双击 MusicWorkbench.exe。 |
| macOS / Apple Silicon | [0.3.4 DMG](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.3.4/MusicWorkbench-0.3.4-arm64.dmg) | 打开 DMG，将 MusicWorkbench.app 拖到应用程序目录或外置盘。 |

Windows 文件的 SHA-256 校验值见[0.3.3 发布页](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.3.3)。Windows 安装和升级方式见[使用说明](使用说明.md)。Mac 的安装步骤、服务准备和日常操作见 [Mac 安装说明](macos-v0.3/Mac安装说明.txt)和 [Mac 使用说明](macos-v0.3/Mac使用说明.txt)。

## 工作台功能

- **本地转码**支持批量转换、整轨 CUE 分轨、编码预设，以及采样率、位深和响度设置。
- **标签与歌词**支持自动匹配、批量编辑、封面管理和同步歌词。写入前可以预览，工作台保留标签备份。
- **音乐库**支持按专辑或曲目浏览、搜索、试听与按标签归档。上述本地功能可独立于下载服务使用。
- **Apple Music 下载**需要用户自己的有效订阅。Windows 使用 WSL1，Mac 使用 Docker Desktop，可从工作台准备本机下载环境。

Windows 安装目录和 Mac DMG 中都附有「更新日志.md」。自动补全的字段保留规则、按系统显示的更新弹窗和 Mac 原生界面改动见 [v0.3.3 更新日志](CHANGELOG-v0.3.3.md)。

## 源码、构建与验收

| 平台 | 源码与构建 | 验收记录 |
| --- | --- | --- |
| Windows x64 | [工作台源码](src)、[重建指南](packaging/windows/README.md)、[构建输入摘要](BUILD-INFO.json) | [Windows 0.3.3 本地验收摘要](validation/v0.3.3.json) |
| macOS arm64 | [Mac 源码和构建入口](macos-v0.3)、[GitHub Actions 工作流](.github/workflows/build-macos-v02.yml) | [macOS 15 和 27 复验](validation/macos-v0.3.4/RELEASE-CHECK.md) |

Windows 安装版与便携版均验证了按系统显示更新、同版本只提醒一次，以及 FLAC、ALAC/MP4 和 WAV 的标签与封面保护。安装升级使用 v0.3.2 作为起点。Mac 验收记录包含 AppKit 原生页面交互、系统盘和 exFAT 卷的组合，以及窗口最小化后的恢复结果。

第三方组件及许可证见[第三方说明](THIRD-PARTY.md)和发行包中的 licenses 目录。
