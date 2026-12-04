# Music 工作台 0.3.1

Music 工作台把 AMDL 下载、fre:ac 本地转码、标签与歌词编辑放在同一个中文桌面应用中。本版提供 Windows x64 和 Apple Silicon Mac 两个平台的成品。

## 下载与安装

| 平台 | 下载文件 | 使用方式 |
| --- | --- | --- |
| Windows 10 / 11 x64 | [安装程序](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.3.1/MusicWorkbench-0.3.1-Setup-x64.exe) | 运行 EXE，按向导安装或更新。 |
| Windows 10 / 11 x64 | [便携版 ZIP](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.3.1/MusicWorkbench-0.3.1-Portable-Windows-x64.zip) | 完整解压到可写目录，双击 MusicWorkbench.exe。 |
| macOS / Apple Silicon | [Liquid Glass 版 DMG](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.3.1/MusicWorkbench-0.3.1-LiquidGlass-arm64.dmg) | 打开 DMG，将 MusicWorkbench.app 拖到应用程序目录或外置盘。 |

各文件的 SHA-256 校验值见[双平台发布页](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.3.1)。Windows 安装和升级方式见[使用说明](使用说明.md)。Mac 的安装步骤、服务准备和日常操作见 [Mac 安装说明](macos-v0.3/Mac安装说明.txt)和 [Mac 使用说明](macos-v0.3/Mac使用说明.txt)。

## 工作台功能

- **本地转码**支持批量转换、整轨 CUE 分轨、编码预设，以及采样率、位深和响度设置。
- **标签与歌词**支持自动匹配、批量编辑、封面管理和同步歌词。写入前可以预览，工作台保留标签备份。
- **音乐库**支持按专辑或曲目浏览、搜索、试听与按标签归档。上述本地功能可独立于下载服务使用。
- **Apple Music 下载**需要用户自己的有效订阅。Windows 使用 WSL1，Mac 使用 Docker Desktop，可从工作台准备本机下载环境。

Mac 版的导航侧栏和搜索栏采用系统原生 Liquid Glass，并跟随浅色或深色外观。Windows 最近的改动见 [0.3.1 变更记录](CHANGELOG-v0.3.1.md)与 [0.3.0 变更记录](CHANGELOG-v0.3.0.md)。

## 源码、构建与验收

| 平台 | 源码与构建 | 验收记录 |
| --- | --- | --- |
| Windows x64 | [工作台源码](src)、[重建指南](packaging/windows/README.md)、[构建输入摘要](BUILD-INFO.json) | [Windows 0.3.1 本地验收摘要](validation/v0.3.1.json) |
| macOS arm64 | [Mac 源码和构建入口](macos-v0.3)、[GitHub Actions 工作流](.github/workflows/build-macos-v02.yml) | [macOS 27 安装包验证](macos-v0.3/BUILD-STATUS.json)、[本次 Actions 运行](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/47250573728) |

Mac 安装包在 macOS 27.0.1 上完成 APFS 和 exFAT 的四种应用、音乐库位置组合验证。Windows 本版验证覆盖冻结程序界面、FLAC 与 AAC 离线转码、便携安装及同版本更新。Windows 标准安装的开始菜单和卸载登记、全新电脑首次导入 WSL1，以及使用真实订阅下载均需另行实测。

第三方组件及许可证见[第三方说明](THIRD-PARTY.md)和发行包中的 licenses 目录。
