# macOS 0.3.6 一键更新与验收

[更新内容](../CHANGELOG-v0.3.6.md) · [开发分支](https://github.com/DSHwithdsh/music-workbench-portable/tree/dev/macos-0.3.6) · [候选包构建](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/49018457886)

## 如何使用

0.3.5 用户需手动安装这版 DMG 一次。把整个应用复制到可写的目录再启动。已安装的 0.3.6 会在启动后后台查询更新，也可以在设置中点「检查更新」。

- 「立即更新」下载同一版本的 Apple Silicon DMG，完成校验后退出、替换并重启。请先完成在途任务，停止工作台启动的下载服务。
- 「稍后提醒」延后 24 小时，在此后的下次启动检查时提醒。「跳过此版本」只对当前更新生效。手动检查可以再次打开更新窗口。
- 下载中可以取消，遇到失败可以重试。重试使用新的临时目录，从头下载。超时、取消、磁盘空间不足或校验失败时不会交给安装程序。
- 在「本版更新日志」里可关闭启动检查。此开关和首次启动后是否自动显示本版更新说明分别保存。

## 更新协议

1. 按稳定版本排序分页查询官方仓库 Releases，忽略其他平台、草稿、预发布及缺少配套附件的记录。旧统一版仅作历史识别。自动安装要求更高的 `vX.Y.Z+macos` 正式标签，两个文件需命名为 `MusicWorkbench-X.Y.Z-arm64.dmg` 和同名附加 `.sha256` 的文件。
2. 核对仓库、标签、附件、大小和 GitHub 的 SHA-256。校验文件须包含相同摘要及精确文件名。流式计算下载文件的实际摘要，三者一致才允许挂载。缺少摘要时禁止一键安装。
3. 只读挂载，在原应用的同一卷准备更新。检查包标识、版本、ARM64 架构、内层镜像、链接和 macOS 包完整性。无需提权。用户配置、音乐库、凭据和容器数据均不在替换范围内。
4. 独立程序收到应用安全退出许可并等待原进程退出，随后交换目录。exFAT 不支持交换时先保留旧应用，再独占目标并移动。新版窗口可见后回传启动确认。启动失败或 90 秒内没有确认会尝试回滚。若进程无法退出或文件身份改变，停止操作以免覆盖外部改动。
5. 若断电、外置卷断开或外部程序干预导致恢复不完整，请保留同目录下的隐藏 `.mwb-update-*` 目录，退出工作台并确认旧包位置后再恢复。自动回滚只覆盖应用替换和启动阶段。

本版按约定使用 SHA-256，没有内置更新公钥或独立发行签名。macOS 本地签名用于核对包的完整性，不能证明发布者身份。若有权发布的账号同时替换安装包和所有摘要，三项校验无法独立识别这种情况。

## 验收与复现

仅在 GitHub 托管机运行，未在用户桌面执行应用、音频、Docker 或安装测试。

- 共同主线 `7587ffb`，从 Mac 0.3.5 交接提交 `c1b4f88` 继续。候选包源码 `2566a02f35066961935a5a5e8afcc9ad7d68e8d2`，版本 0.3.6，构建号 306.1。后续增加独立网络检查及文档，未更改包内代码。
- 通过 Actions 手动运行 `build-macos-v02.yml`，runner 选 macos-15。源码和打包应用各 299/299，离线子集 149/149，无跳过。覆盖摘要不一致、截断、超量、错误来源、禁止降级、提醒设置和忙碌任务保护。
- [第一轮](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/49017936662)发现 exFAT 拒绝排他重命名，停止旧构建。[修正后的专项检查](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/49018154590)在 APFS 和 exFAT 上用模拟应用验证成功启动和启动失败回滚，均保留模拟设置。
- [联网专项检查](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/49019465845)使用 storage_probe 输入。读取公开的 0.3.5 Mac 发行记录和真实附件，取消首次下载后从头重试，核对三份摘要、进度、挂载及应用检查。无安装、无新发行。
- 测试脚本 verify_update_restart.py 使用本次真实 DMG，模拟较低的当前版本进行筛选，用本地文件代替网络响应，完成暂存、实际替换、重启、主窗口确认及设置保留。没有发布虚构版本。未验证未来 0.3.7 的真实跨版本升级。
- 通过 macOS 15 干净安装和 macOS 27 与 0.3.4 共存的测试 PKG 验收及合成音频播放。PKG 仅供测试。未使用真实用户账号、会话或音乐库。未进行 Developer ID 公证。

候选文件 `MusicWorkbench-0.3.6-arm64.dmg` 共 140134511 字节。交付副本逐字节比对及同名校验文件验证通过。

```text
e5ffc21fee5e692f346dbfdb06c4587cb4c072ee0bb9d957de73ebd87f39129e  MusicWorkbench-0.3.6-arm64.dmg
```

## 外置盘原位更新

[专项重启演练](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/49021192484)在 GitHub 托管 Mac 的 2 GB exFAT 磁盘镜像上执行。输入为 storage_probe=true、launcher_runtime_run=49018457886。工作流固定本次 306.1 摘要，避免误用其他包。使用同一个正式构建流程产出的候选 DMG 进行演练，原应用位于 /Volumes/MWREPLAY 下含中文、空格与 # 的目录。

实测同卷准备、替换前后目录身份改变、原路径下的应用校验、新窗口启动确认、旧包清理及模拟配置保留均通过。未在用户的物理外置硬盘上运行。请从可写目录启动应用，确保系统临时目录可存放下载镜像，外置盘可同时存放两份应用。更新完成前不要拔盘。

[完整工作流](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/49018457886)六个常规作业通过，两项可选调试作业未启用。macOS 27.0.1 的 APFS 和 exFAT 应用与两种音乐库交叉组合均为 299/299，无跳过。两份应用正常退出后运行镜像均已卸载。托管 Mac 的 Docker 引擎在等待期内未就绪，未在该 Mac 实装下载服务。独立 ARM64 服务作业通过。

## 正式发布

[Mac 0.3.6 正式发行页](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.3.6%2Bmacos) · [公开附件清单](../validation/releases/v0.3.6+macos.json)

标签指向已验收的 2566a02。发布前核对草稿的两个附件，发布后重新下载并比对公开 DMG 和校验文件，摘要与上述候选包一致。用实际发行列表回放 0.3.5 的 Mac 更新检查，选中 v0.3.6+macos。0.3.5 用户仍需手动安装这次更新。未合并主线，未修改 Windows 发布及全局 Latest。
