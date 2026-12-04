# 早期设计、修订与验收记录

本文将 v0.2.1 至 v0.3.1 的 25 项工作及第 001 项返工从 52 份本地规格、结果记录中整理为可查阅的技术历史。编号对应原任务，同一版本可能经历多次打包。下表中的数字来自当次记录，平台、模拟条件和缺测场景随各行说明。当前实现及后续改动见[项目交接说明](../../HANDOVER.md)、[v0.3.2 更新说明](../../CHANGELOG-v0.3.2.md)和 [v0.3.3 更新说明](../../CHANGELOG-v0.3.3.md)。

## v0.2.1 搜索、服务与覆盖安装

| 原编号 | 设计目标及实现选择 | 当时的回归结果与后续查找入口 |
| --- | --- | --- |
| 001 | 搜索默认「综合」，通过 Apple Music 商店页面查询，使用 iTunes 补充或回退，保留每个结果所属地区。 | 两套当时代码树的目录测试各 18 项。关注 [music_catalog.py](../../src/music_catalog.py) 与[目录测试](../../src/test_music_catalog.py)。 |
| 001 返工 | 从用户粘贴的文字中提取 Apple Music 链接，剔除句尾半角及全角标点，保留专辑链接中指定曲目的查询参数。 | 两套代码树各 18 项。回归样例应同时覆盖尾部感叹号和带曲目 ID 的专辑链接。 |
| 002 | Windows 检查 WSL1 功能，按需申请系统授权，重启后允许重试，以原用户身份导入离线发行版。 | 服务测试 15 项，组合测试 33 项。干净系统启用和真实用户登录留待实机。见[服务管理测试](../../src/test_service_manager.py)。 |
| 003 | 允许按需启动、取消双端口就绪等待，以及只停止本应用拥有的服务。会话和启动标识用于区分其他进程。 | 当时等待上限为 240 秒，77 项离线测试覆盖 Windows 及 Mac 镜像代码；真实服务生命周期未在这轮验证。 |
| 004 | 同时准备 Windows 安装程序、便携 ZIP 和 Apple Silicon 构建材料。通过安装、覆盖和卸载核对用户数据。 | 冻结程序 58 项通过，5 类合成数据在验收后仍在。Mac BuildKit 清单有 35 项，这一步只交付构建材料。[v0.2.1 验收](../../validation/v0.2.1.json) |
| 005 | 修复 Windows 启动器传递工作目录、参数和环境的方式；服务早退时呈现错误，就绪后才继续操作。 | 合成参数通过转发检查。冻结程序 60 项通过、1 项跳过。历史服务代码集中于 [service_manager.py](../../src/service_manager.py)。 |
| 006 | 安装器识别现有安装版及便携目录，替换旧程序文件并保护源码目录。保留设置、AMDL 配置、音乐、日志、标签备份及服务运行数据。 | 全新安装、旧安装器、解压 ZIP、开发目录保护均有样本。维护覆盖流程时见[安装器构建代码](../../packaging/windows/build_installer.py)。 |
| 007 | 修正 WSL1 环境中服务启动时的挂载与文件系统兼容性，保持原启动参数及生命周期语义。 | 源码套件 42 项通过；冻结程序 60 项通过、1 项跳过。可选真实服务验收仍依赖具备相应环境的机器。 |
| 008 | 定位登录前退出码 9，处理旧运行目录残留的空占位文件，检查运行时设备类型并保护其他文件。 | 合成输入到达登录回调；源码 42 项通过、1 项跳过，冻结程序 60 项通过、1 项跳过。此证据不覆盖真实账号、双重认证或下载。 |
| 009 | 准备 v0.2.1 源码提交和 7 个发布资产，区分本地制作完成与 GitHub 交付。 | 当时 GitHub 写入认证未就绪，记录仅证明本地产物已准备。 |
| 010 | 将上述交付发布为公开预发行版。 | 公开记录位于 [v0.2.1 Release](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.2.1)。 |

## v0.2.2 桌面布局、更新与账号保存

| 原编号 | 设计目标及实现选择 | 当时的回归结果与后续查找入口 |
| --- | --- | --- |
| 011 | 重排六个页面的导航、卡片和设置页滚动布局，使常用操作在较小窗口中可见。 | Windows Tk 在 1040×700 和 1366×840 下检查；对应 Mac 源码当时在 Windows 上检查。当前 Windows 主界面见 [apple_music_ui.py](../../src/apple_music_ui.py)。 |
| 012 | Tk 根窗口创建前启用 Windows Per-Monitor V2，用点指定字体，并按工作区尺寸约束窗口。 | 100%、125%、150%、200% 共 24 项检查，测试显示器为 192 DPI。没有覆盖实体双屏间拖动。 |
| 013 | 将新布局与 DPI 行为打入 v0.2.2 初始候选。 | 候选清单 612 项，检查六个页面及 192 DPI；最终重打包见 015。 |
| 014 | 使用 Windows 当前用户的 DPAPI 保存登录资料，服务就绪后才保存；安装器区分新装、更新及降级。 | 8 种安装样本，53 项自动测试通过、1 项跳过。测试使用合成凭据。见[凭据存储](../../src/credentials_store.py)及其[测试](../../src/test_credentials_store.py)。 |
| 015 | 使用改进后的安装器和账号存储逻辑重打 v0.2.2。 | 4 条安装路径、617 项清单；合成加密数据的恢复与清理均有验收。[v0.2.2 更新说明](../../CHANGELOG-v0.2.2.md) · [Windows 验收](../../validation/v0.2.2.json) |

## v0.3.0 本地音乐工作流

| 原编号 | 设计目标及实现选择 | 当时的回归结果与后续查找入口 |
| --- | --- | --- |
| 016 | 集成十个 fre:ac 预设、采样率和位深转换、响度处理与整轨 CUE 分轨，保留自定义预设。 | 82 项通过、1 项跳过；3 个分轨解码后拼接与源 PCM 一致。见[引擎](../../src/freac_engine.py)与[用例](../../src/test_freac_engine.py)。 |
| 017 | 在工作台内实现标签、封面、歌词和重命名四个页签。批量编辑保留未填写的曲目原值；写入支持备份、恢复和音频校验。 | 89 项通过、1 项跳过；曾检查 Apple 封面及 LRCLIB 在线响应。当前写入语义见 [music_tags.py](../../src/music_tags.py)，Windows 界面见 [music_tags_ui.py](../../src/music_tags_ui.py)。 |
| 018 | 集成专辑分组、曲库试听、逐曲队列、仅重试失败项、下载前查重、自动后处理与版本检查。本地功能独立于下载服务。 | 121 项通过、1 项跳过；独立工作流覆盖不探测端口、不启动服务，外部登录与设备交互使用模拟。见[工作流测试](../../src/test_v030_workflows.py)。 |
| 019 | 生成 v0.3.0 初始安装器和便携包，验证现有用户的覆盖升级。 | 清单 637 项，5 类用户数据和 2 份合成 DPAPI 数据参加升级验证。DPI 检查区分实际 168 DPI 和软件覆盖 200%。 |
| 020 | 增加四种下载目录层级、冲突编号、旧任务目录迁移预览、歌词联动，以及四个区域的定位文件和右键操作。 | 130 项通过、1 项跳过；12 次实际打开并关闭原生菜单，未触发 WSL 探测。见[整理模块](../../src/music_organizer.py)和[回归用例](../../src/test_music_organizer.py)。 |
| 021 | 把目录和右键改动纳入 v0.3.0 最终候选，再走一遍升级路径。 | Windows 源码 130 项通过、1 项跳过，冻结程序 77 项通过、1 项跳过，4 条安装路径通过。[v0.3.0 验收](../../validation/v0.3.0.json) |

## v0.3.1 会话、路径及排版

| 原编号 | 设计目标及实现选择 | 当时的回归结果与后续查找入口 |
| --- | --- | --- |
| 022 | 避免把状态行或说明文字识别成验证码提示，延迟 350 毫秒发送输入；取消过时的验证码请求时保留有效会话。 | 15 项验证码专用回归，整体 142 项通过、1 项跳过。子进程用固定输出模拟。Windows 登录逻辑随后继续演进，维护时配合[当前登录界面测试](../../src/test_windows_login_ui.py)和[会话测试](../../src/test_windows_session.py)。 |
| 023 | 使用 Windows Shell 的 PIDL 定位文件，查找已归档的输出，支持复制目录；批量与 CUE 使用自选输出路径，FFmpeg 子进程显式指定运行环境。 | 源码 146 项通过、1 项跳过，冻结程序 79 项通过、1 项跳过。Unicode 路径完成真实 PIDL 往返；当时未人工确认 Explorer 选中的行。 |
| 024 | 完成 Windows v0.3.1 源码、ZIP、EXE 和 Mac BuildKit，重复覆盖安装及资料保留验证。 | Windows 146 项通过、1 项跳过，Mac 构建材料的宿主测试 19 项，Windows 清单 637 项。[v0.3.1 验收](../../validation/v0.3.1.json) |
| 025 | 在同版本内调整六个主页面和 MusicTag 四页签的字体、间距、网格与窗口最小尺寸。 | 专项布局检查 5,432 次，Tk 回调错误为零；综合套件 146 项通过、1 项跳过。含 1×、2× 编辑流程的额外结果见[独立布局报告](../../validation/history/v0.3.1-windows-layout.json)与[可重跑脚本说明](../../validation/history/README.md)。 |

## Apple Silicon 构建证据

Mac 早期 BuildKit、实际生成的 ARM DMG 和后来的界面修订分别有独立记录。下列提交链接固定到包含对应验收 JSON 的 Git 树，可用于复核产物名、校验值、工具链或测试环境。当前 Mac 构建入口为 [build_macos.py](../../macos-v0.3/build_macos.py)。

| 版本或候选 | 验收记录 |
| --- | --- |
| v0.2.2 初次 ARM 构建 | [初次构建 JSON](../../validation/history/v0.2.2-mac-initial.json) |
| v0.2.2 R2 | [BUILD-STATUS.json](https://github.com/DSHwithdsh/music-workbench-portable/blob/0c12c4a1fd4d2c1173c515514355f8c0af524ab5/macos-v0.2/BUILD-STATUS.json) |
| v0.3.0 | [BUILD-STATUS.json](https://github.com/DSHwithdsh/music-workbench-portable/blob/05baa77987a21d84adb865b5a15931395380bde1/macos-v0.3/BUILD-STATUS.json) |
| v0.3.1 | [BUILD-STATUS.json](https://github.com/DSHwithdsh/music-workbench-portable/blob/7281bf89ac4d38059f767c52bcf137f7f86d621d/macos-v0.3/BUILD-STATUS.json) |
| v0.3.1 Liquid Glass | [BUILD-STATUS.json](https://github.com/DSHwithdsh/music-workbench-portable/blob/a128e6d3fdf531bd4c86713ccd21b055d45b5428/macos-v0.3/BUILD-STATUS.json) |
| v0.3.1 Liquid Glass R2 | [BUILD-STATUS.json](https://github.com/DSHwithdsh/music-workbench-portable/blob/3fbaf975f6cf9f9f03f0cb75c7f3ea468dc11a02/macos-v0.3/BUILD-STATUS.json) |
| v0.3.2 | [BUILD-STATUS.json](https://github.com/DSHwithdsh/music-workbench-portable/blob/3c17faab7ea84639c4dcf54864f1b11a62ba2fcc/macos-v0.3/BUILD-STATUS.json) · [公共发行资产核验](../../validation/history/v0.3.2-public-release.json) |
| v0.3.3 | [BUILD-STATUS.json](https://github.com/DSHwithdsh/music-workbench-portable/blob/b3a1d02a75a71815384de786efd6814984183737/macos-v0.3/BUILD-STATUS.json) |

历史 Windows 开发检出的 26 个 Python 源文件及测试在当前代码树均有对应文件。个别早期实现已由后续窗口、登录和版本通知改动替代。追溯差异时可使用 `git log --follow -- src/<文件名>`。跨平台版本迭代中的本地集成说明、v0.3.0 与 v0.3.1 日志在当前仓库已有相同内容。[集成说明](../integration-notes.md) · [v0.3.0 更新日志](../../CHANGELOG-v0.3.0.md) · [v0.3.1 更新日志](../../CHANGELOG-v0.3.1.md)
