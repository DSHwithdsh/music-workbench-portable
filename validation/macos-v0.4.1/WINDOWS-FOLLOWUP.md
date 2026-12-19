# Windows 维护者复验清单

对照版本为 [Windows 0.4.1 的发布提交](https://github.com/DSHwithdsh/music-workbench-portable/tree/95dc59f41551221fd5b7d5ae0a5c0f763698c027)。以下结论来自两套源码对照和临时 Mac 上的测试。Windows 端还需独立复验，现有 Windows 发行附件未改动。

## 两端的源码有多少相同

对照 [Windows 正式版](https://github.com/DSHwithdsh/music-workbench-portable/tree/95dc59f41551221fd5b7d5ae0a5c0f763698c027/extensions/navidrome) 与 [Mac 候选版](https://github.com/DSHwithdsh/music-workbench-portable/tree/336cd336ac5aa1c69937dba2c16ee8f60ec33331/macos-v0.3/extensions/navidrome)，12 个同名 Python 模块中有 2 个逐字节相同。[Windows 分支后续提交](https://github.com/DSHwithdsh/music-workbench-portable/commit/5070ae5ae26c22251f62721caaff1c4d0edc6dbc)只补充交接和验收资料。

| 模块 | 主要差异 |
| --- | --- |
| `nd_manage`、`nd_worker` | 曲库管理和工作进程入口完全相同。 |
| `nd_api`、`nd_files` | Mac 有混合文字搜索、首次扫描重试和文件系统适配。 |
| `nd_remote`、`nd_sync` | Mac 修正发送 FLAC 的参数，并在实际写入前再次检查大量文件消失。 |
| `nd_engine`、`nd_trees`、`nd_sftp` | 系统错误、路径、试听、文件发布和 SSH 客户端按平台处理。 |
| `nd_release`、`nd_deploy`、`nd_service` | 软件包格式、CPU 架构和系统服务不同。Mac 使用当前用户的 LaunchAgent。 |

## 服务器助手发送 FLAC

[Windows nd_remote.py 第 174 行](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/extensions/navidrome/nd_remote.py#L174)向 `file_hash` 传入 `stop.is_set`。而 [Windows music_core.py 第 431 行](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/src/music_core.py#L431)会调用 `cancel.is_set()`。传入绑定方法会让该调用失败。Mac 端使用同一写法时，[实际发送命令失败](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50413358922/job/155545111969)。[修复](https://github.com/DSHwithdsh/music-workbench-portable/commit/20a0ba0fb60cf525444fb089ae09e6b668165db1)将参数改成 `cancel=stop`。[打包助手复测](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50413890936/job/155546887038)通过。

1. 建立临时服务器、空曲库和仅允许上传的助手。配对后关闭并重新打开工作台。用 FFmpeg 生成带中文文件名的短 FLAC。
2. 从「曲库管理与同步 → 服务器助手」发送一次，核对两端 SHA-256、扫描和审计。再发送同名文件，确认原文件保留。还要检查取消和撤销授权。
3. [现有助手测试](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/validation/windows/check_assistant.py#L97)在验证分块传输时直接调用 `request`，跳过了出错的上层入口。建议补测 `Assistant.handle(..., "upload", ...)` 和打包后工作进程，参考 [Mac 命令入口](../../macos-v0.3/evidence/check_assistant.py)与[打包助手](../../macos-v0.3/evidence/verify_assistant_cli.py)。

## 双向同步时目录突然缺失

[Windows nd_sync.py](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/extensions/navidrome/nd_sync.py#L643)在预览时检查大量缺失，确认时只为回收操作重新统计。若预览后文件突然消失而目录标记仍可读，其他操作也应暂停。

- 准备至少 15 个文件并同步，建立基线。两侧各增加一个文件并预览。只移动一侧的 12 个既有文件，保留根目录标记，随后确认「同步全部新增」。
- 检查两端新增文件均未被复制。恢复原目录后重新比较，另测唯一改名、回收与恢复、同名不同内容。核对改名前后的内容摘要，避免将已经确认的改名计作批量缺失。
- 参考 [Mac 的确认前复检](https://github.com/DSHwithdsh/music-workbench-portable/commit/48b37593b52d97ec4263b5b9ec2a56f93763e157)和[本地及 SFTP 测试](../../macos-v0.3/evidence/check_navidrome_features.py)。SMB 并发修改请通过第二个 SMB 客户端执行，绕过共享服务直接写底层磁盘可能导致挂载端继续使用缓存。

## 其他差异

[0.4.0 复验清单](../macos-v0.4.0/WINDOWS-FOLLOWUP.md)中的混合文字搜索与首次扫描重试仍适用于这一对照提交。钥匙串授权和工作台的宿主代码由 Mac 端单独维护。

如果 Windows 维护者确认需要修复，请重新构建 Windows 扩展、更新 Windows 宿主固定的 ZIP 摘要并重新构建主程序。已有的 Mac ZIP 和摘要只适用于 Apple Silicon Mac。
