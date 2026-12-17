# Music 工作台维护交接

## Windows 0.4.0 与后续 Navidrome 扩展

[Windows 0.4.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.0%2Bwindows) 已发布，源码为 `b8af10e`。[发行清单](validation/releases/v0.4.0+windows.json)与[正式版验收](validation/windows/v0.4.0-release.json)分别记录公开附件和实测范围。扩展 1.0.0 按需下载，只连接已有服务器。

后续 Windows 版本应在同一个可选扩展中加入「一键部署 Navidrome」。保留现有连接入口，主程序不捆绑服务端。详见[后续版本的一键部署计划](docs/windows-navidrome.md#后续版本的一键部署计划)。版本号尚未指定。

## 双端 0.3.4

Windows 真机修复合入 `fc5e30b`，基于 `a6d79b3` 和 [Windows 11 复验](validation/windows/v0.3.4-desktop.md)。WSL 查询被拒绝时只提示检查权限。Windows 10 不在本轮验收范围内。正式安装器使用仓库中的原始 AppId，不分发独立 ID 的测试安装器。

Mac 首次发行采用 `b7c1ada`，见[原始文件摘要](validation/releases/v0.3.4-mac-initial.json)和[初次验收](validation/macos-v0.3.4/RELEASE-CHECK.md)。后续提交 `5dd0f07` 和 `63a99b7` 修正空列表、原生日志和更新说明。[双端更新](CHANGELOG-v0.3.4.md)按系统分节，打包前须检查平台筛选结果。两端版本均为 0.3.4，先前安装同版本的 Mac 用户需手动替换应用。

[正式构建 b50f833](https://github.com/DSHwithdsh/music-workbench-portable/tree/b50f8337f05196c74ff8957ee0d885f462d31b85) · [双端验收](validation/v0.3.4.json) · [Mac 304.2 复验](validation/macos-v0.3.4/UNIFIED.md) · [发行清单](validation/releases/v0.3.4.json)

## 下版协作

双方以 `main` 为共同起点，先同步通用逻辑和对应回归用例，再由各端独立打包。Windows 端负责 Windows 流程与专属发布，Mac mini 只负责 Mac 流程与专属发布。详细步骤和更新兼容性见[发布手册](docs/releasing.md)。

## 原始 macOS 交接快照（8d95f8a，以下状态仅供追溯）

基于 `ae97f3d`，分支 `dev/macos-0.3.4`，Windows 保持原版。先读[用户可见变化](CHANGELOG-v0.3.4.md)、[回归对照](validation/macos-v0.3.4/AUDIT-TRACE.md)和[构建及复验步骤](validation/macos-v0.3.4/README.md)。其中 `build/local-candidates/` 下的链接仅指构建机产物，不随 Git 克隆；新构建须使用自己的摘要及报告。

- 发现页多选与焦点：`native_discover.m` 发出 `ids` 与 `focus`，`src/mac_native_discover.py` 验证条目，独立工具栏动作忽略旧选区。任务准备、失败恢复及取消见 `src/apple_music_ui.py`、`src/music_app.py` 和 `src/music_core.py`（均在 `macos-v0.3` 下）。
- 在已准备 Mac 依赖的 `macos-v0.3` 下运行 `w=$(mktemp -d) && MUSIC_WORKBENCH_ROOT="$w/state" .venv/bin/python -B src/mac_entry.py --offline-self-test "$w/report.json"`。本地源码、冻结版、镜像与 exFAT 副本均通过同一批 140 项。PKG 展开与 ZIP 比对 814 项一致，非实装。
- 额外媒体联测限制子进程仅运行随包 FFmpeg，42 项中 40 项通过、2 项失败；其中标签回执测试请求 FLAC/AAC 转码。需在专用机开放正常 fre:ac 路径复测并确认原因，不视作完整媒体验收通过。
- 下一步：补齐原始 P0/P1/P2 清单逐条核对，按[桌面验收](validation/macos-v0.3.4/DESKTOP-ACCEPTANCE.md)和[安装验收](validation/macos-v0.3.4/INSTALL-ACCEPTANCE.md)检查独立图形会话、旧系统回退及 0.3.3 共存。暂不打正式标签。

当前正式版的源代码由 `v0.3.4` 标识。该标签已从首次 Mac 构建更新至双端代码。已有克隆须先核对本地标签指向，避免误用旧二进制和旧摘要。

## 从一份新克隆开始

```sh
git clone https://github.com/DSHwithdsh/music-workbench-portable.git
cd music-workbench-portable
git switch -c feature/your-change
```

普通克隆使用 `main`。要单独检出某一版发行源码，在新克隆中运行 `git switch --detach v0.3.4`。排查时先记下系统、架构、应用版本、安装位置及复现步骤，使下一位维护者可以在相同条件下验证。

| 开发任务 | 生产入口与代码 | 回归与判断依据 |
| --- | --- | --- |
| 桌面导航、搜索、任务队列 | Windows 的 [apple_music_ui.py](src/apple_music_ui.py)、[music_app.py](src/music_app.py)；Mac 有同名控制器，另有 [mac_glass.py](macos-v0.3/src/mac_glass.py) 与 AppKit | 搜索、选中、跨页发送和任务日志可走完整 UI；Mac 在 [正式截图与报告](validation/macos-v0.3.4/UNIFIED.md) 对照深浅色及控件状态 |
| 下载与归档 | [music_catalog.py](src/music_catalog.py) 解析目录；[music_core.py](src/music_core.py) 的 `Pipeline` 处理下载、转码、校验和发布；[music_organizer.py](src/music_organizer.py) 管理命名、冲突和同名附属文件 | [流水线测试](src/test_pipeline.py)、[工作流测试](src/test_v030_workflows.py)，Mac 副本位于 [Mac 源码目录](macos-v0.3/src) |
| 本地转码、DSP、CUE | [freac_engine.py](src/freac_engine.py)；Mac 编码器及工具路径见 [mac_runtime.py](macos-v0.3/src/mac_runtime.py) | [编码器测试](src/test_freac_engine.py)，使用合成音频验证采样率、格式和分轨 |
| 标签、封面和歌词 | [music_matching.py](src/music_matching.py) 查候选；[music_tags.py](src/music_tags.py) 读写并备份；[music_tags_ui.py](src/music_tags_ui.py) 和 [Mac 原生标签视图](macos-v0.3/src/mac_native_tags.py) 处理用户操作 | [标签事务](src/test_music_tags.py) 和工作流测试覆盖逐字段补空、封面、音频校验和冲突 |
| 本地音乐库 | [music_library.py](src/music_library.py)、[music_library_ui.py](src/music_library_ui.py)；Mac 网格与表格见 [native_library.m](macos-v0.3/native_library.m) | [音乐库测试](src/test_music_library.py)、[Mac 界面验收](macos-v0.3/src/mac_ui_acceptance.py) |
| 下载服务与登录 | Windows 用 [service_manager.py](src/service_manager.py)、[credentials_store.py](src/credentials_store.py)；Mac 用 [mac_service.py](macos-v0.3/src/mac_service.py)、[mac_docker_setup.py](macos-v0.3/src/mac_docker_setup.py) | [Windows 冻结版登录测试](validation/windows_login/README.md) 使用合成输入；Mac 有 [ARM 离线服务验收](macos-v0.3/verify_service_arm64.py) |
| Mac 安装、窗口和退出 | [launcher.m](macos-v0.3/launcher.m) 挂载随包运行环境及转发复开；[mac_stability.py](macos-v0.3/src/mac_stability.py) 恢复窗口 | [真实安装与退出测试](macos-v0.3/verify_mac_storage.py) 验证恢复同一窗口、独立诊断及运行映像卸载 |
| 更新及版本日志 | 两平台均有 `app_updater.py`、`release_notice.py`。Mac 更新检查从 Release 选择 ARM DMG | [当前更新日志](CHANGELOG-v0.3.4.md)、[更新提示测试](src/test_release_notice.py)、[Mac 更新测试](macos-v0.3/src/test_app_updater.py) |

## 构建、证据与外部输入

- **Windows x64** 使用 CPython 3.14、Tk、PyInstaller、Mutagen 与 Inno Setup。从已发布的 v0.2.0 便携 ZIP 中按 SHA-256 恢复固定工具和服务资源。[Windows 重建指南](packaging/windows/README.md)含 ZIP、EXE 和升级验收命令。需要追溯 WSL1 镜像的组成时，参见[原始镜像配方](packaging/legacy-rootfs/README.md)。[v0.3.4 安装与升级验收](validation/v0.3.4.json)
- **Apple Silicon Mac** 在原生 ARM 环境使用 Python、Tk、Clang 与 PyInstaller。构建脚本从 v0.2.1 BuildKit 恢复固定原生输入并检查哈希，使用 Homebrew 准备宿主工具。Mac 工作流支持独立 UI、外置卷、服务和完整 DMG 验收。[本机构建入口](macos-v0.3/在Mac上构建.command) · [Actions 配方](.github/workflows/build-macos-v02.yml) · [最终安装报告](macos-v0.3/BUILD-STATUS.json)
- **交付追溯** 用 [版本发布手册](docs/releasing.md) 核对从源码、Actions 构建、安装文件到公开下载的对应关系。维护者可以从自己机器匿名核验公开资产。[v0.3.4 公开文件清单](validation/releases/v0.3.4.json)
- **历史资料** 从 [25 项开发任务及返工的技术记录](docs/history/README.md) 查找原设计、修订原因和对应测试。[早期集成笔记](docs/integration-notes.md)与[组件调试经验](docs/component-notes.md)记录了单工具的行为。`packaging/v0.2-local/`、`macos-v0.2/` 保存早期实现。

## 已知限制

Windows 11 已验证 WSL1 部署与恢复已有会话，标准安装和卸载使用独立注册 ID。Windows 10 不在验收范围。Mac 使用云端 Apple Silicon 和挂载的 exFAT 卷，未做实体双屏拖动、人工听音或真实账号在线下载。旧版手柄失焦问题见 [#2](https://github.com/DSHwithdsh/music-workbench-portable/issues/2)，本次未宣称修复。
