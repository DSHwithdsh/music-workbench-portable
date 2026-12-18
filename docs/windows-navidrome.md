# Windows 0.4.0 · Navidrome 扩展开发与复验

本文保留 0.4.0 的开发与测试范围。当前版本请先读 [Windows 0.4.1 交接](../HANDOVER.md)和[验收记录](../validation/windows/v0.4.1-release.json)。

安装器、便携包和 Navidrome 扩展随 [Windows 0.4.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.0%2Bwindows) 一同发布。按[使用说明](../使用说明.md)安装主程序。需要 Navidrome 时，在「扩展中心」点击「从 GitHub 下载并安装」，确认后才会下载独立组件。安装完成后可单独启用。

- [正式发行文件与 SHA-256](../validation/releases/v0.4.0+windows.json)记录本次公开的六个附件，发布源提交为 `b8af10e`。
- [正式版验收](../validation/windows/v0.4.0-release.json)包含两个发行包的隔离升级、回滚、本地入库和公开下载结果。[Windows 工作流](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50151718359)已通过。在线安装在隔离的源码界面中复验，两个发行包分别验证扩展进程和文件交付。
- [首轮候选版测试](../validation/windows/v0.4.0-local.json)保留加入同页下载前的测试结果。请用正式版清单校验下载文件。

**SMB 限制**　这台 Windows 11 机器上，打包程序访问本机 SMB 共享时收到 WinError 65。源码进程已通过同目录访问和普通命名共享入库。在[独立的 Windows Server 2025 托管机](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50156084539)上，从正式发布页取回的两个发行包均通过本机 SMB 入库、服务端确认和同一文件防重复复制测试。该环境也通过了标准安装和卸载。尚未在第二台 Windows 11 或实际 Mac mini 共享上复核。

## 0.4.0 开发边界

本体提供扩展入口、受控安装、独立存储、凭据加密和成功归档通知。扩展负责服务器访问、文件校验与入库。主程序和组件分别打包，不附带 Navidrome 服务端。默认没有组件，安装与启用分开确认，自动入库还需单独确认。已安装的组件在新窗口启动时按上次状态恢复。工作台关闭后不留传输助手。

仅做单向新增和曲库确认。没有部署系统服务、开放防火墙、远程覆盖、移动、删除、双向同步、SFTP、服务器助手或用户管理功能。不需要给现有服务器加装插件。macOS 源码和构建未修改。

## 一键部署历史计划（已在 Windows 0.4.1 实现）

**本节是后续开发需求，0.4.0 尚未实现。** 已确认的目标是在现有可选组件中加入一键部署。下面是建议的 Windows 首版流程和验收范围。

1. 启用组件后提供「连接已有服务器」和「在这台电脑上新建服务器」。前者沿用已有流程，不下载或启动服务端。后者只部署到当前 Windows 电脑。
2. 先检查已有服务、端口占用和目录权限。已有实例时优先引导连接，避免重复安装。展示拟使用的端口、音乐目录、数据目录和服务运行方式，允许修改。默认仅供本机使用，局域网开放另行确认。
3. 用户确认后，从 Navidrome 官方 GitHub 获取兼容 Windows x64 的安装包。核对官方发布信息、固定的可信版本与摘要、下载文件的 SHA-256。校验缺失或失败就停止。仅安装服务需要时请求系统授权，不让工作台长期以管理员运行。
4. 安装并验证本机服务可用后，打开首次管理账号设置页。用户自行设置密码，再回到扩展验证连接和曲库。自动入库依旧单独确认。遇到安装中断或权限拒绝时，只清理本次创建的内容，不改动原有服务、配置、数据库和音乐。
5. 在干净的 Windows 环境验证安装版和便携版，包括中文路径、取消、损坏包、端口冲突、重复执行、重启恢复及卸载后的数据保留。停用或卸载组件不应连带卸载独立服务器。

参考 [Navidrome 官方 Windows 安装文档](https://www.navidrome.org/docs/installation/windows/)。下方 M0 记录了已有 MSI 检查和回环服务测试，正式服务部署仍需另验。

## M0 · 挂载点和服务端核验

| 位置 | Windows 挂载点和行为 |
| --- | --- |
| `src/music_app.py` | 在启动下载时固定自动入库的目标连接。之后切换当前页面或改自动目标，不会转投已开始的任务。 |
| `src/music_core.py` | `Pipeline.download` 在 `after_download` 完成发布和校验后调用 `notify_archived`。只有状态为“完成”且有 `verified` 记录才发通知。已跳过、取消、失败、纯本地转码、CUE 分轨均不会触发。入队异常不修改本地归档结果。 |
| `src/extension_host.py` | `Store.on_archive` 保留 FLAC 的最终路径及摘要，按连接写入加密的收件箱。`ScopedVault` 使用 Windows 当前用户 DPAPI，另加组件、连接、用途及记录标识。Apple 登录沿用原参数。 |
| `src/apple_music_ui.py`、`src/extension_ui.py`、`src/music_library_ui.py` | 扩展中心、目录验证、自动开关、预览、队列、搜索试听和右键发送入口。未安装或停用时不会执行组件代码。 |
| `src/portable_entry.py` | `--extension-worker` 独立无窗口进程，使用匿名管道。退出时先请求停止，超时后关闭专属作业对象。每个工作台目录仅允许一个队列写入进程。 |

对照 `macos-v0.3/src/music_core.py` 的 `Pipeline.download`、`after_download` 和 `publish_download`，建议 Mac 端沿用最终归档回执语义。外部接口为 `on_archived([{"path": "...", "sha256": "..."}])`，回调可返回一条简短提示。凭据、UI 和进程收尾由各平台实现。此处只读对照，尚未抽取公共目录。

Windows 探针使用 [Navidrome v0.65.0](https://github.com/navidrome/navidrome/releases/tag/v0.65.0) 的 x64 MSI 和 ZIP，校验摘要见实测记录。MSI 的 Authenticode 查询结果为 `NotSigned`。只读取 Windows Installer 表并用 `msiexec /a` 展开安装介质。两个包中的 Navidrome.exe 摘要相同。

| MSI 实际字段 | 读到的值 |
| --- | --- |
| `ND_PORT` | `4533` |
| `ND_MUSICFOLDER` | `C:\Music` |
| `ND_DATAFOLDER` | `C:\ProgramData\Navidrome` |
| `ServiceInstall` | `Navidrome`，类型 16，启动项 2 |
| `ServiceControl` | 事件值 163，等待值 1 |
| 服务参数 | `service execute --configfile "[MSI_INSTALLATIONDIRECTORY]navidrome.ini" --logfile "[ND_DATAFOLDER]\navidrome.log"` |

服务测试从展开的程序单独启动两个 `127.0.0.1` 动态端口实例，分别有自己的数据目录、音乐目录和随机测试账号。测试中执行了 CLI 离线备份、恢复、重新登录和曲目复核。没有向本机注册服务。尚需干净 Windows 虚拟机验证正式 MSI 安装、服务重启、卸载和数据保留。展开介质和读取服务表无法证明这些行为。

## M1 · 数据和故障处理

1. **安装与信任**　只接受固定清单、固定摘要的独立 ZIP。先核对整包 SHA-256，再核对成员、清单和权限，不解压到用户目录。启用与加载再次核验。仅在用户点击「从 GitHub 下载并安装」并确认后，读取与当前客户端版本对应的 `v0.4.0+windows` 正式发布页。只下载独立扩展 ZIP 和它的 `.sha256`，核对官方 API 摘要、校验文件、本地重算值及主程序内置值。安装完成后再读回核对。扩展的版本独立为 1.0.0，不单独建 Release。没有引入签名密钥，固定摘要意味着更新组件前需同步更新受信的主程序。子进程用当前账户运行，只提供故障隔离，不构成第三方代码的安全沙箱。
2. **绑定**　先登录，选账号可见的音乐库。留空目录得到只读连接。写入前用户需确认临时合成测试曲，只有目标库识别且内容校验成功才保存连接。成功时留一个 32 字节的随机验证标记。选择原有映射盘时解析为 UNC，不创建映射或修改共享权限。目录变更、标记丢失或库权限撤回会阻止继续写入。测试曲验证等待上限为 35 秒，服务器未及时扫描时检查目录、监听或定时扫描设置。
3. **隔离**　程序目录下的 `data/extensions/navidrome` 保存包和启用标识，`state/<连接 ID>/` 保存连接、收件箱和独立 SQLite 队列。登录信息、路由、归档通知与任务载荷按用途加密。界面用的文件名、相对目标名和状态字段在本地数据库中可读。请勿上传整个数据目录。卸载组件会保留本机连接和队列。要删除凭据和记录，先逐一移除连接。
4. **入队和写入**　每份归档通知先提交事务，再移除收件箱文件。同一连接按源路径和摘要去重。手动确认令牌绑定目标且限时有效。只接收 FLAC，默认使用 `专辑艺人/专辑/歌曲名.flac`，支持按专辑、沿用本地目录和模板。验证解码、大小、源与目标 SHA-256。暂存文件和目标同目录，断点内容必须与原件前缀完全一致。先放配套歌词及缺失封面，音频最后改名且不覆盖。相同文件只作确认，遇到同名不同内容则停止并保留双方。中断或冲突可能留下隐藏的 `.mw-*.part`，不要在等待续传时手动删除。
5. **扫描与确认**　API 使用 [Navidrome 的 Subsonic 接口](https://www.navidrome.org/docs/developers/subsonic-api/)和 [OpenSubsonic tokenInfo](https://opensubsonic.github.io/docs/endpoints/tokeninfo/)。认证字段放在 POST 请求体，不跟随重定向。建议 HTTPS。合并相邻传输批次的目录。普通账号等待服务器扫描。管理员在确认版本支持定向扫描后才发送 `startScan`。[0.58.0 实现](https://github.com/navidrome/navidrome/blob/v0.58.0/server/subsonic/library_scanning.go)只支持全库扫描，[0.59.0 实现](https://github.com/navidrome/navidrome/blob/v0.59.0/server/subsonic/library_scanning.go)已有 `target`。以所选库筛选搜索结果，结合路径、标签、文件大小、时长、音频规格和最终文件摘要，唯一匹配才显示“已入库”。多项相符或尚未索引时只重查，不重传。外置多语言文件完整保留与服务器能否逐一解析是两项独立验收。
6. **恢复**　离线退避、文件占用短重试。鉴权失败会停止该连接的自动重试。WinError 65 时不改 Windows 设置，不替用户映射盘符，不尝试其他目标。可以停用或重新登录后重试。“跳过”保留记录，批量重试不会重新发送它，选中单条后可明确重试。暂停在当前步骤结束后生效。

## 构建与复验

使用 [Windows 构建指南](../packaging/windows/README.md)的 64 位环境。组件脚本按固定顺序和时间戳打包 UTF-8、LF 内容。通常直接构建即可。若有意变更 `extensions/navidrome`，审查清单、权限及所有组件源文件后，运行 `python packaging/windows/build_extension.py --output build/v0.4.0-extensions --refresh-pin`。检查 `src/extension_host.py` 摘要变化后再打包主程序。不要以跳过摘要校验来测试。

以下测试全部使用未运行过的程序副本和**新建**输出目录。准备官方解包后的 Navidrome.exe、ffmpeg.exe 和 ffprobe.exe，放到同一个测试目录。不要把服务端或测试账户打进主程序。

```powershell
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
$app = (Resolve-Path build\v0.4.0-portable\MusicWorkbench).Path
$server = (Resolve-Path build\nd-qa\Navidrome.exe).Path
$zip = (Resolve-Path build\v0.4.0-extensions\mw-ext-navidrome-1.0.0-windows-x64.zip).Path
$env:PYTHONPATH = (Resolve-Path .\src).Path
$common = @('--app', $app, '--server', $server, '--package', $zip)
& $python -B -X utf8 validation/windows/test_navidrome.py
& $python -B -X utf8 validation/windows/extension_idle.py --output build/idle-clean
& $python -B -X utf8 validation/windows/extension_idle.py --output build/idle-off --disabled-package $zip
& $python -B -X utf8 validation/windows/extension_desktop.py @common --output build/desktop
& $python -B -X utf8 validation/windows/verify_navidrome.py @common --output build/nd-portable
& $python -B -X utf8 validation/windows/extension_resilience.py @common --output build/interrupt
& $python -B -X utf8 validation/windows/extension_app_lifetime.py @common --output build/lifetime
```

安装器的程序副本在 `build/v0.4.0-installer/payload/MusicWorkbench`，更换 `$app` 后需重新生成 `$common`。`verify_navidrome.py` 的下载输入由合成 ALAC 提供，转码、数据校验、服务器、API 和播放调用均实际执行。试听验证到 Windows 播放 API 成功返回，未人工听音。`extension_idle.py` 记录当前 Python 进程的网络与新建进程审计事件，关闭独立的 GitHub 更新检查，不是系统抓包。

在已获准使用本机管理共享的测试环境，运行 `extension_share_probe.py @common --output build/loopback-share` 比较源码和冻结程序。它只访问临时测试目录，不配置共享。任何一侧不通都以非零状态退出。也可给 `verify_navidrome.py` 添加 `--source --named-share <全新空目录> <对应的本机测试共享名>` 复测普通共享，共享名要求以 `MW040Test` 开头。严禁指向实际曲库。

`verify_update_handoff.py --help` 列出升级验证所需的文件。使用留存的 0.3.7 和 0.3.8 两种干净程序目录，以及本次安装器、便携 ZIP、扩展 ZIP（`--extension`）和三份校验文件。测试核对旧客户端两个更新模块的原始摘要，模拟官方 API 和下载传输，实际展开、启动 0.4.0 更新助手、重启与核对清理。`update_preservation.py <0.3.8> <0.4.0> --prior <0.3.7>` 另测启动失败回滚和重试。所有窗口与数据均在测试副本中创建。

公开后用 `extension_desktop.py --live-release @common --output build/live-desktop` 复验按需安装、用户取消、校验失败后重试、单独启用、连接测试库和退出。只从官方仓库获取扩展，其余使用合成数据和回环服务器。

需要在一次性 Windows 测试机上验证已发布的附件时，可手动运行 `build-windows.yml`，选择分支 `dev/windows-0.4.0` 和选项 `verify_published`。该模式跳过打包，只对已核验的安装版、便携版和独立扩展做检查。它在 GitHub 托管机中执行标准安装和卸载，用既有的本机管理共享比较两种扩展进程，再从源码界面触发在线安装。不会创建共享、注册 Navidrome 服务或上传测试机文件。

## 后续验收

本地演示脚本为 `validation/windows/extension_demo.py`，沿用 `--app`、`--package`、`--server` 和单独的 `--work` 临时根目录。仅接受本次已校验的服务端可执行文件。演示明确征得同意后创建一次性测试曲库和 10 首合成歌曲，先发送其中 3 首。退出时清理临时数据。加 `--verify` 可自动验证 3 首歌曲在服务器上可查询且内容摘要一致。不要在此演示中添加真实文件或账号。

本轮另用没有内嵌歌词的合成歌曲分别验证主歌词文件。服务器能读到同名 LRC 的 100 毫秒起始时间、同名 TTML 的 200 毫秒起始时间。仅提供 `.ja.lrc` 和 `.zh-Hans.lrc` 时文件内容一致，但测试实例返回 0 组歌词。需要服务器显示时，请保留同名主歌词或内嵌歌词。

- 在第二台 Windows 11 上复跑打包版共享探针。此机最小 PyInstaller 程序和独立 C# 程序调用 `GetFileAttributesW` 均收到 65。C# 对照测试的系统文件跟踪记录为 `STATUS_NETWORK_OPEN_RESTRICTION`，同一文件用普通 Python 经共享访问及直接访问本地路径都成功。没有证据能指认特定安全产品或策略。不可据此认定所有局域网共享都会失败，也不可将源码版通过计为交付包通过。
- Windows → Mac mini 的联调需独立测试曲库、普通 SMB 共享和受限测试账号，分别核对扫描权限、目录可见性、长路径和 Unicode 名称。不要对实际曲库试写。确认之前保留此项为未测。
- 干净 Windows VM 复验 MSI 按预期安装、卸载与服务行为。真实 WSL 和 Apple 登录完全独立，本轮没有启动真实下载会话。
