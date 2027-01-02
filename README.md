# Music 工作台

Music 工作台把 AMDL 下载、fre:ac 本地转码、标签与歌词编辑放在同一个中文桌面应用中。本版提供 Windows x64 和 Apple Silicon Mac 两个平台的成品。

接手开发请从 [维护交接](HANDOVER.md) 开始。这里列有两套源码的模块入口、可运行的测试、构建依赖和仍需真机复核的问题。[AI 协作入口](AGENTS.md) · [发布与校验](docs/releasing.md)

## Windows 0.4.8 下载安装

[正式发布页 v0.4.8+windows](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.8%2Bwindows) · [更新日志](CHANGELOG-v0.4.8.md) · [校验清单](validation/releases/v0.4.8+windows.json) · [验收记录](validation/windows/v0.4.8-release.json)

如果旧版的「检查更新」无法检测到新版本，可以直接下载下方对应的包，无需逐版升级。

| 系统 | 官方下载 | 安装与升级 |
| --- | --- | --- |
| Windows 10 / 11 x64 | [下载安装版 EXE](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.8%2Bwindows/MusicWorkbench-0.4.8-Setup-x64.exe) | 退出工作台，运行安装程序。已有安装版请选择原安装目录覆盖升级。 |
| Windows 10 / 11 x64 | [下载便携版 ZIP](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.8%2Bwindows/MusicWorkbench-0.4.8-Portable-Windows-x64.zip) | 退出工作台，先备份原目录。完整解压到可写目录，运行 MusicWorkbench.exe。确认配置和曲库正常后再处理旧目录。 |

## Windows 0.4.8 更新

- **MiniMax 联网选歌**　通过 `/v1/responses` 联网检索，M4 系列默认使用低思考深度。后续批次超时或失败时保留已选歌曲。
- **节奏筛选与批量打标**　可按 BPM 范围或快慢筛选。「批量识别曲库…」将识别结果加密缓存，不修改音频文件。
- **动态热词**　点击「AI 整理热词」，根据曲库统计生成最多 9 个可点击的中文热词。
- **歌单追加与导出**　可按预览顺序去重后追加到自己已有的普通歌单，或导出 UTF-8 格式的 M3U8 文件。
- **界面提示与组件更新**　界面回调出错时用红字显示原因，取消生成和预览为空时也有提示。Navidrome 组件升级至 1.2.2。[完整更新说明](CHANGELOG-v0.4.8.md)

Navidrome 组件版本更新为 1.2.2。请在「扩展中心」安装或更新[组件 1.2.2](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.8%2Bwindows/mw-ext-navidrome-1.2.2-windows-x64.zip)，确认权限后重新启用。原连接和队列会保留，无需重装服务器。[服务器助手 1.0.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.8%2Bwindows/mw-nd-assistant-1.0.0-windows-x64.zip) 仅配对管理时需要。只用下载、转码和标签功能时无需安装组件。

[双端下载首页](https://github.com/DSHwithdsh/music-workbench-portable#readme) · [macOS Apple Silicon 正式版](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.1%2Bmacos)

Windows 安装和升级方式见[使用说明](使用说明.md)。Mac 的安装步骤、服务准备和日常操作见 [Mac 安装说明](macos-v0.3/Mac安装说明.txt)和 [Mac 使用说明](macos-v0.3/Mac使用说明.txt)。

## 工作台功能

- **本地转码**支持批量转换、整轨 CUE 分轨、编码预设，以及采样率、位深和响度设置。
- **标签与歌词**支持自动匹配、批量编辑、封面管理和同步歌词。写入前可以预览，工作台保留标签备份。
- **音乐库**支持按专辑或曲目浏览、搜索、试听与按标签归档。上述本地功能可独立于下载服务使用。
- **Apple Music 下载**需要用户自己的有效订阅。Windows 使用 WSL1，Mac 使用 Docker Desktop，可从工作台准备本机下载环境。

两端首次启动会显示各自平台的更新内容，同一版本只提醒一次。Windows 下载服务使用 WSL1，Mac 版采用 ad hoc 签名，未经 Apple 公证。

## 源码、构建与验收

| 平台 | 源码与构建 | 验收记录 |
| --- | --- | --- |
| Windows x64 | [工作台源码](src) · [重建指南](packaging/windows/README.md) · [发布提交 31cf8eb](https://github.com/DSHwithdsh/music-workbench-portable/tree/31cf8eb92f236629cfd4ccbc556d386570619325) | [本版验收](validation/windows/v0.4.8-release.json) · [公开附件清单](validation/releases/v0.4.8+windows.json) |
| macOS arm64 | [Mac 源码和构建入口](https://github.com/DSHwithdsh/music-workbench-portable/tree/dev/macos-0.4.1/macos-v0.3) | [独立交接记录](https://github.com/DSHwithdsh/music-workbench-portable/blob/main/HANDOVER.md) |

本版在 Windows 11 x64 与 GitHub 的 Windows Server 2025 临时环境中验收。未使用真实账号或付费 AI 服务，未复测 Windows 10 和真实 WSL 会话。

第三方组件及许可证见[第三方说明](THIRD-PARTY.md)和发行包中的 licenses 目录。
