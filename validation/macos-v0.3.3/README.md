# Apple Silicon 开发与验收基线 · v0.3.3

对照 v0.3.3 行为时，使用正式发布的 DMG 和本目录的验收资料。DMG 由提交 `3ebd8b2c4a1866fc3910b5b3c5df4b047d6e7858` 构建，发布标签随后加入了验收摘要。测试主机为 macOS 27.0.1、arm64，发布文件的 SHA-256 为 `83c2abad8c237014ba133065b6249683e59783d63144de88547cf3116d3d9298`。[正式发布](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.3.3) · [构建运行记录](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/47388600256) · [包与截图的校验摘要](../../macos-v0.3/BUILD-STATUS.json)

## 从干净克隆构建

在已安装 Apple 开发工具和原生 Homebrew 的 Apple Silicon Mac 上，从仓库根目录执行下列命令。脚本安装 Python 3.14、Tk、FFmpeg、GPAC 和 CMake，创建虚拟环境，恢复指定的外部输入，构建后打开 `macos-v0.3/dist/`。构建和包内自测的输出位于 `macos-v0.3/build/reports/`。[构建入口](../../macos-v0.3/在Mac上构建.command) · [Python 依赖](../../macos-v0.3/requirements-macos.txt) · [打包、签名与自测](../../macos-v0.3/build_macos.py)

```sh
cd macos-v0.3
zsh 在Mac上构建.command
```

| 需要找的输入 | 来源与版本 |
| --- | --- |
| AMDL、下载服务和 fre:ac | 构建脚本从历史 **v0.2.1 Mac ARM64 BuildKit** 恢复 AMDL 可执行文件、服务归档、fre:ac 1.1.7 DMG 和对应源码包，并校验 ZIP 及四个文件各自的 SHA-256。[固定 URL、成员与校验值](../../macos-v0.3/restore_release_inputs.py) |
| AMDL 原生二进制的构建来源 | 已记录上游提交、源码摘要、Go 版本，以及 `darwin/arm64` 目标。[来源清单](../../macos-v0.3/BUILD-PROVENANCE.json) · [从上游准备组件](../../macos-v0.3/prepare_assets.py) |
| AAC 编码器及第三方许可 | `build_macos.py` 下载并校验 FDK AAC 2.0.3 源码后编译。fre:ac、Mutagen 以及其他组件的许可与来源单独保留。[第三方来源](../../macos-v0.3/licenses/SOURCES.txt) · [项目第三方清单](../../THIRD-PARTY.md) |

Homebrew 工具版本和构建时生成的运行时 ID 可以随重建变化。上面的 DMG 校验值用于识别正式发布文件。历史 BuildKit 是 Mac 构建的依赖，清理旧 Release 资产时需保留这一输入。

## 修改入口

| 工作项 | 从这里开始 |
| --- | --- |
| 页面、原生按钮、表格和 Retina 图像 | [主界面控制器](../../macos-v0.3/src/apple_music_ui.py)、[AppKit 事件与布局](../../macos-v0.3/src/mac_glass.py)、[原生窗口和子页面](../../macos-v0.3/native_glass.m)、[封面预览像素预算](../../macos-v0.3/src/mac_artwork.py)。原生事件经过主界面循环处理。 |
| 标签、转码、音乐库 | [标签读写](../../macos-v0.3/src/music_tags.py)、[转码与 CUE](../../macos-v0.3/src/freac_engine.py)、[音乐库](../../macos-v0.3/src/music_library.py)、[流水线及自动补空](../../macos-v0.3/src/music_core.py)。涉及共用行为时也检查 [Windows 源码](../../src)。 |
| Finder 复开、最小化、外置盘和退出 | [外层启动器与挂载生命周期](../../macos-v0.3/launcher.m)、[窗口恢复](../../macos-v0.3/src/mac_stability.py)、[应用与音乐库的跨卷验收](../../macos-v0.3/verify_mac_storage.py)。外层应用可放在 exFAT，内部只读 Mac 格式镜像保留框架所需的链接结构。 |
| 下载环境、服务、软件更新 | [Docker 准备流程](../../macos-v0.3/src/mac_docker_setup.py)、[服务控制器](../../macos-v0.3/src/mac_service.py)、[更新检查](../../macos-v0.3/src/app_updater.py)、[按平台显示更新说明](../../macos-v0.3/src/release_notice.py)。本地转码、标签、音乐库页面须独立于下载服务。 |

## 运行回归

在 GitHub Actions 选择 **Build MusicWorkbench 0.3.3 for Apple Silicon**，选择要验证的分支并手动运行。文件名 `build-macos-v02.yml` 沿用了项目早期名称。选择 `runner=xcode-27` 并保持各个专项开关关闭，将构建 DMG 并在另一台 macOS 27 机器上安装同一份镜像。[工作流及参数](../../.github/workflows/build-macos-v02.yml)

| 修改类型 | 可先运行的专项作业 |
| --- | --- |
| 页面、深浅色、Retina 或封面 | 勾选 `glass_only`，选择 `preview_runner=xcode-27`。测试用本地生成的封面和音频驱动真实 AppKit 控件。[界面与截图用例](../../macos-v0.3/src/mac_ui_acceptance.py) |
| Finder 打开、最小化后恢复或退出清理 | 勾选 `launcher_probe`。默认运行小型 Tk 应用，验证系统盘与 exFAT。正式包还需跑完整安装验收。[测试入口](../../macos-v0.3/evidence/probe_launcher.py) |
| 跨卷操作、CUE 文件名或 Unicode | 勾选 `storage_probe`，检查 APFS、exFAT 的文件身份与名称规范化。[测试入口](../../macos-v0.3/evidence/probe_darwin_volume.py) |
| ARM 服务启动与升级 | 勾选 `service_only`。该回归在 Linux ARM、无网络的合成登录输入下运行。[验收脚本](../../macos-v0.3/verify_service_arm64.py) |

## 已验证的行为

| 证据 | 实际覆盖 |
| --- | --- |
| [源码自测](reports/source-tests.json) · [冻结应用自测](reports/frozen-self-test.json) | 各 188 项通过，报告列出每个用例名称。 |
| [四种安装与音乐库组合](reports/storage-matrix.json) | [系统盘应用与系统盘音乐库](reports/system-self-test.json)、[系统盘应用与 exFAT 音乐库](reports/apfs-to-exfat.json)、[exFAT 应用与系统盘音乐库](reports/exfat-to-apfs.json)、[exFAT 应用与 exFAT 音乐库](reports/self-test.json)，每种组合各 188 项。exFAT 来自真实挂载的测试磁盘映像。 |
| [原生界面数据](reports/gui-smoke.json) · [两卷退出清理](reports/launcher-exit.json) | 覆盖六个页面、真实标签和歌词写入、封面导出、恢复原窗口和退出后释放运行镜像。界面报告对应下方的 exFAT 截图。 |
| [文件系统诊断](reports/probe.jsonl) · [诊断回归记录](reports/probe-tests.log) | 保留文件写入前后的文件身份、Unicode 名称和跨卷发布检查结果。 |
| [Docker 安装](reports/docker-install.json) · [ARM 服务](reports/service-startup.json) | Mac 已核验官方下载摘要、本地 DMG 安装、签名、ARM64 和凭据助手。Mac 验收机上的 Docker 引擎未就绪。服务的离线启动和升级由独立 Linux ARM 作业验证。 |

这次验收没有使用真实 Apple Music 账号下载。Retina 用例验证 1×、2× 原生渲染与预览图实际像素；两台不同倍率的实体显示器之间移动窗口仍待实机验证。

## 14 张原始界面截图

这些 PNG 来自同一份正式包安装在 exFAT 后的 `gui-smoke` 作业。搜索结果、曲库与封面由测试夹具生成。浅深色、紧凑窗口以及 1×、2× 样本各保留原始像素。图片原名和 SHA-256 可与包验收摘要中 `native_gui` 的 `location = exfat` 一项逐张比对。

| 页面或控件 | 原图 |
| --- | --- |
| 搜索发现 | [浅色](screenshots/gui-smoke-light.png) · [深色](screenshots/gui-smoke-dark.png) · [紧凑窗口](screenshots/gui-smoke-compact.png) |
| 我的音乐库 | [专辑网格](screenshots/gui-smoke-library-native-albums.png) · [曲目列表](screenshots/gui-smoke-library-native-tracks.png) |
| MusicTag Studio | [表格与标签编辑](screenshots/gui-smoke-tags-data.png) |
| 本地转码 | [浅色](screenshots/gui-smoke-forms-convert-light.png) · [深色](screenshots/gui-smoke-forms-convert-dark.png) |
| 设置 | [浅色](screenshots/gui-smoke-forms-settings-light.png) · [深色](screenshots/gui-smoke-forms-settings-dark.png) |
| 下载与任务 | [浅色](screenshots/gui-smoke-queue-light.png) · [深色](screenshots/gui-smoke-queue-dark.png) |
| 原生输出单选按钮 | [1× 原图](screenshots/gui-smoke-native-radio-1x.png) · [2× 原图](screenshots/gui-smoke-native-radio-2x.png) |

在本目录执行 `shasum -a 256 -c SHA256SUMS` 可核对 14 个 PNG 和 13 份原始报告。[完整文件校验清单](SHA256SUMS)
