# Music 工作台开发入口

本仓库同时维护 Windows x64 和 Apple Silicon macOS。接手时先读 [维护交接](HANDOVER.md)，再查看当前任务涉及的平台代码。当前双端正式版为 [v0.3.4](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.3.4)。

## 从下一版开始的分工

- 两端都从最新的 `origin/main` 同步通用代码。共享逻辑修复先合入主分支，另一端同步并跑回归，避免在平台分支独立重写同一功能。
- Mac mini 上的 Codex 只维护、打包和发布 macOS。Windows 上的 Codex 只维护、打包和发布 Windows。各自使用独立的 Release 标签，保留另一平台的附件和标签。
- 发布前先按[平台发布交接](docs/releasing.md)验证各自的更新检测和历史客户端升级路径。

## 在哪里修改

- Windows 桌面入口在 `src/portable_entry.py`，主界面在 `src/apple_music_ui.py`。构建与验证命令见 [Windows 指南](packaging/windows/README.md)。
- Mac 桌面入口在 `macos-v0.3/src/mac_entry.py`，AppKit 原生控件由 `macos-v0.3/native_*.m` 和 `macos-v0.3/src/mac_*.py` 接入。参照 [Mac 验收资料](validation/macos-v0.3.4/UNIFIED.md)。历史移植位于 `macos-v0.2/`。
- 两个平台各自打包自己的 Python 源码。修改共享的标签、流水线或更新规则时，请检查两个目录中的同名模块和测试；平台差异见 [维护交接](HANDOVER.md)。

## 现有用户依赖的行为

- 本地转码、CUE 分轨、标签及歌词编辑、浏览与试听音乐库、归档、检查更新可独立使用。进入这些页面时不探测下载端口、启动 WSL 或拉起 Docker。
- 下载后的自动补全只填空字段，保留已有标签的多值、已有封面和独立歌词设置。写入前检查源文件是否已变化。用合成音频验证元数据、封面及 PCM。
- 保留便携路径、空格与中文目录支持。Mac 应用和音乐库支持分别置于系统 APFS 或外置 exFAT 卷。修改窗口、服务或挂载逻辑时，检查最小化后恢复同一窗口，以及关闭后应用拥有的资源得到释放。
- 更新提示按应用版本与当前平台读取。关闭同版本提示和关闭后续自动提醒是两项不同操作。

## 多方协作

从当前 `main` 建任务分支。在 PR 中写明复现条件、改动的平台、运行过的命令、实际结果和仍需实机验证的部分。前端与后端并行改动时，记录共享的事件字段、回调入口或设置键，接手方就能从提交定位接口。用于验收的截图、音频和日志请使用合成数据；真实账号、会话、音乐库和本机配置留在运行环境中。

日常开发使用新建的测试目录。发版时用独立构建产物复验，按 [发布与核验](docs/releasing.md) 归档。
