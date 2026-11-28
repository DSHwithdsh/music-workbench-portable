# Music 工作台维护交接

| 资料 | 位置 |
| --- | --- |
| Windows v0.2.1 便携版、安装版、校验文件 | [GitHub Release](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.2.1) |
| Windows v0.1 便携版与历史发布记录 | [v0.1.0 Release](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.1.0) |
| Windows 应用源码、测试和使用说明 | [src](src)、[使用说明](使用说明.md) |
| Windows 构建流程、Python 依赖版本、安装器配方 | [Windows 构建指南](packaging/windows/README.md)、[v0.2 原始构建配方](packaging/v0.2-local) |
| Mac 源码、构建脚本、固定版本的依赖来源 | [macos-v0.2](macos-v0.2)、[GitHub Actions](.github/workflows/build-macos-v02.yml) |
| Mac v0.2.1 Apple Silicon 构建预览包 | [BuildKit ZIP](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.2.1/MusicWorkbench-0.2.1-Mac-ARM64-BuildKit.zip)、[构建说明](macos-v0.2/Mac使用说明.txt) |
| 设计取舍、组件边界与后续验收 | [集成与验收笔记](docs/integration-notes.md)、[v0.2.1 发布验收](validation/v0.2.1.json)、[v0.2.0 历史重建验证](validation/v0.2.0-rebuild.json)、[Mac 构建状态](macos-v0.2/BUILD-STATUS.json) |
| v0.2.1 变更及第三方材料 | [变更记录](CHANGELOG-v0.2.1.md)、[第三方组件](THIRD-PARTY.md)、[Mac 依赖及许可](macos-v0.2/licenses/SOURCES.txt) |

## 接手维护

1. 用自己的 GitHub 账号克隆仓库。共同维护者可在分支提交修改，开 Pull Request 供团队检查。需要合并或发布时，由仓库所有者在 GitHub 为该账号分配相应权限。
2. 修改 Windows 功能前，从 `src/portable_entry.py` 和相应测试入手。Mac 的入口是 `macos-v0.2/src/mac_entry.py`。两套源码各有平台适配，修改共用功能时分别对照。
3. 构建和验收都放在新的目录。验证使用合成音频及自己的测试账号。用实际发行包检查解压、启动、格式转换、标签写入和服务准备。安装器与 Mac 发布还要记录本文链接的待验收项目。
4. 维护新版本时一起更新变更记录、使用说明和验收结果。新版本使用新的标签和 Release，上传各平台成品与 SHA256 文件。用未登录的浏览器验证公开下载，并比对下载文件的哈希。发行内容通过明确文件清单收集，运行生成的设置、账号缓存、日志、音乐及标签备份留在本机。

Windows 便携包的本地转码与标签编辑可独立运行。在线匹配需要网络。Windows 下载首次需要准备自己的 WSL1 环境并完成登录。Mac 下载首次需要 Docker Desktop 和自己的交互登录。Mac 构建包面向接手开发的人，需要在 Apple Silicon Mac 原生构建。
