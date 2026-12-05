# Music 工作台维护交接

从 GitHub 普通克隆可获得当前 Windows 和 Mac 的源码、测试、打包配方、历史设计资料及发布验收证据。正式发行的二进制和大型固定依赖保存在 GitHub Releases。现行基线为 [v0.3.3](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.3.3)，对应的发布源码为 [b3a1d02](https://github.com/DSHwithdsh/music-workbench-portable/tree/b3a1d02a75a71815384de786efd6814984183737)。

## 从一份新克隆开始

```sh
git clone https://github.com/DSHwithdsh/music-workbench-portable.git
cd music-workbench-portable
git switch -c feature/your-change
```

普通克隆使用 `main`。要单独检出某一版发行源码，在新克隆中运行 `git switch --detach v0.3.3`。排查时先记下系统、架构、应用版本、安装位置及复现步骤，使下一位维护者可以在相同条件下验证。

| 开发任务 | 生产入口与代码 | 回归与判断依据 |
| --- | --- | --- |
| 桌面导航、搜索、任务队列 | Windows 的 [apple_music_ui.py](src/apple_music_ui.py)、[music_app.py](src/music_app.py)；Mac 有同名控制器，另有 [mac_glass.py](macos-v0.3/src/mac_glass.py) 与 AppKit | 搜索、选中、跨页发送和任务日志可走完整 UI；Mac 在 [正式截图与报告](validation/macos-v0.3.3/README.md) 对照深浅色及控件状态 |
| 下载与归档 | [music_catalog.py](src/music_catalog.py) 解析目录；[music_core.py](src/music_core.py) 的 `Pipeline` 处理下载、转码、校验和发布；[music_organizer.py](src/music_organizer.py) 管理命名、冲突和同名附属文件 | [流水线测试](src/test_pipeline.py)、[工作流测试](src/test_v030_workflows.py)，Mac 副本位于 [Mac 源码目录](macos-v0.3/src) |
| 本地转码、DSP、CUE | [freac_engine.py](src/freac_engine.py)；Mac 编码器及工具路径见 [mac_runtime.py](macos-v0.3/src/mac_runtime.py) | [编码器测试](src/test_freac_engine.py)，使用合成音频验证采样率、格式和分轨 |
| 标签、封面和歌词 | [music_matching.py](src/music_matching.py) 查候选；[music_tags.py](src/music_tags.py) 读写并备份；[music_tags_ui.py](src/music_tags_ui.py) 和 [Mac 原生标签视图](macos-v0.3/src/mac_native_tags.py) 处理用户操作 | [标签事务](src/test_music_tags.py) 和工作流测试覆盖逐字段补空、封面、音频校验和冲突 |
| 本地音乐库 | [music_library.py](src/music_library.py)、[music_library_ui.py](src/music_library_ui.py)；Mac 网格与表格见 [native_library.m](macos-v0.3/native_library.m) | [音乐库测试](src/test_music_library.py)、[Mac 界面验收](macos-v0.3/src/mac_ui_acceptance.py) |
| 下载服务与登录 | Windows 用 [service_manager.py](src/service_manager.py)、[credentials_store.py](src/credentials_store.py)；Mac 用 [mac_service.py](macos-v0.3/src/mac_service.py)、[mac_docker_setup.py](macos-v0.3/src/mac_docker_setup.py) | [Windows 冻结版登录测试](validation/windows_login/README.md) 使用合成输入；Mac 有 [ARM 离线服务验收](macos-v0.3/verify_service_arm64.py) |
| Mac 安装、窗口和退出 | [launcher.m](macos-v0.3/launcher.m) 挂载随包运行环境及转发复开；[mac_stability.py](macos-v0.3/src/mac_stability.py) 恢复窗口 | [真实安装与退出测试](macos-v0.3/verify_mac_storage.py) 验证恢复同一窗口、独立诊断及运行映像卸载 |
| Mac 闪退（[Issue #2](https://github.com/DSHwithdsh/music-workbench-portable/issues/2)） | [native_gc_guard.m](macos-v0.3/native_gc_guard.m) 在 GameControllerUI 载入时让 `AlertPresentationAssertion` 不再析构；触发条件是手柄接入后应用失去前台 | [复现、最小复现与原版/候选对照](validation/macos-v0.3.3-gc-guard/README.md)；手柄真实接入与搜索框 SIGABRT 仍待真机复核 |
| 更新及版本日志 | 两平台均有 `app_updater.py`、`release_notice.py`。Mac 更新检查从 Release 选择 ARM DMG | [当前更新日志](CHANGELOG-v0.3.3.md)、[更新提示测试](src/test_release_notice.py)、[Mac 更新测试](macos-v0.3/src/test_app_updater.py) |

## 构建、证据与外部输入

- **Windows x64** 使用 CPython 3.14、Tk、PyInstaller、Mutagen 与 Inno Setup。从已发布的 v0.2.0 便携 ZIP 中按 SHA-256 恢复固定工具和服务资源。[Windows 重建指南](packaging/windows/README.md)含 ZIP、EXE 和升级验收命令。需要追溯 WSL1 镜像的组成时，参见[原始镜像配方](packaging/legacy-rootfs/README.md)。[v0.3.3 安装与升级验收](validation/v0.3.3.json)
- **Apple Silicon Mac** 在原生 ARM 环境使用 Python、Tk、Clang 与 PyInstaller。构建脚本从 v0.2.1 BuildKit 恢复固定原生输入并检查哈希，使用 Homebrew 准备宿主工具。Mac 工作流支持独立 UI、外置卷、服务和完整 DMG 验收。[本机构建入口](macos-v0.3/在Mac上构建.command) · [Actions 配方](.github/workflows/build-macos-v02.yml) · [最终安装报告](macos-v0.3/BUILD-STATUS.json)
- **交付追溯** 用 [版本发布手册](docs/releasing.md) 核对从源码、Actions 构建、安装文件到公开下载的对应关系。维护者可以从自己机器匿名核验公开资产。[v0.3.3 公开文件清单](validation/releases/v0.3.3.json)
- **历史资料** 从 [25 项开发任务及返工的技术记录](docs/history/README.md) 查找原设计、修订原因和对应测试。[早期集成笔记](docs/integration-notes.md)与[组件调试经验](docs/component-notes.md)记录了单工具的行为。`packaging/v0.2-local/`、`macos-v0.2/` 保存早期实现。

## 后续真机复核

1. Windows 服务登录的项目回归覆盖模拟 WSL 协议。首装启用 WSL1、重启和真实账号登录下载需要有权限的 Windows 用户另行实测。关联反馈见 [GitHub Issue #1](https://github.com/DSHwithdsh/music-workbench-portable/issues/1)，v0.3.2 的修复记录见 [变更日志](CHANGELOG-v0.3.2.md)。
2. Mac v0.3.3 的完整安装验收在 macOS 27.0.1 arm64 进行，四种 APFS/exFAT 组合各通过 188 项。外置文件系统由挂载的 exFAT 测试卷提供。1× 和 2× 原生控件及封面已检查，实体双屏之间拖动窗口仍待复核。Mac 验收机成功安装 Docker，但引擎未就绪。离线服务启动通过独立 Linux ARM 回归，Mac 上用真实账号完成下载仍需真机复核。[Docker 安装报告](validation/macos-v0.3.3/reports/docker-install.json) · [ARM 离线回归](validation/macos-v0.3.3/reports/service-startup.json)
3. 已验证最小化后恢复原窗口。旧版另有一次偶发异常退出，没有对应的系统崩溃报告。若复现，记录版本、最后操作、异常类型和崩溃线程，分享前去掉用户名与本机路径。

4. Mac v0.3.3 的 GameControllerUI 主线程 SIGTRAP（[Issue #2](https://github.com/DSHwithdsh/music-workbench-portable/issues/2)）已定位：手柄接入后应用失去前台，`GCUINavigationSession` 发出的 `AlertPresentationAssertion` token 未 `-invalidate` 即被 Tk 的自动释放池析构，deinit 触发 `brk #1`。候选修复与原版/候选对照见 [GameControllerUI 断言守卫验收](validation/macos-v0.3.3-gc-guard/README.md)。仍待真机复核：手柄真实接入 + 失去前台的多轮结果、v0.3.2 搜索框 SIGABRT（`PyEval_RestoreThread` NULL tstate）、守卫泄漏 token 的长期影响。

协作入口为 [AGENTS.md](AGENTS.md)。提交新任务时，把与其相关的模块、测试和报告链接放进问题或 PR，其他 AI 即可按同一基线接续。
