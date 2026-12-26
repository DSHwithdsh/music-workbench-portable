# Music 工作台 · HarmonyOS PC 0.1.0

原生 Stage / ArkUI / ArkTS 工程，C++17 媒体核心由 Node-API 加载，设备类型仅 `2in1`。本分支为开发版本。当前调试产物未签名，适用于模拟器验证。真机需要与设备、应用身份匹配的开发者签名。

[开发交接](HANDOVER.md) · [技术可行性](docs/feasibility.md) · [三端对照](docs/parity.md) · [验收记录](../validation/harmonyos-v0.1.0/README.md)

## 找歌与下载

首次启动可以跳过五步引导，稍后在设置中打开「使用指南」。在「搜索与发现」按地区检索 Apple 曲库，打开专辑、勾选歌曲或粘贴分享链接。可以直接导入已有下载，也可连接[下载服务](service/README.md)。在搜索页点「只看可下载」，或直接在下载页按名称和链接检索当前来源。选择输出位置和格式后开始，支持多首、单曲多格式、暂停、取消、失败重试、校验查重和加入音乐库。下载操作不依赖扩展中心。新装时默认按艺人及专辑保存，可选单层目录或直接保存。转码后的空白标签补全可选，原文件保留原始内容。

### 本机下载服务

在 openEuler ARM64 普通账户中，现可用 `--lookup-apple` 查询 Apple 单曲或专辑、用 `--fetch-to` 从独立的 HTTPS 文件来源取整曲，核对后再离线交给鸿蒙。见[命令和示例](service/README.md)与[实测](../validation/harmonyos-v0.1.0/openeuler-fetch.md)。尚未从 Apple 获取整曲文件。

打开「下载与任务 → 音乐下载 → 本机服务设置」，可按三步指南连接同机 openEuler 服务。解压开发包后在 Linux 目录运行 `bash service/start.sh` 可先验证 192 秒合成曲。也可选自己的音乐文件夹或 HTTPS 清单。应用只在你发起检查或配对时连接。可用连接文件或公开文本核对指纹，再输入六位码。完成后点「断开并停止」。

查看[安装与操作](docs/development-kit.md)、[服务参数](service/README.md)和[模拟器与独立 Linux 实测](../validation/harmonyos-v0.1.0/desktop-service.md)。真机的融合开发引擎和系统转发仍需验证。此服务不依赖 Navidrome，不读取 Apple 登录会话。已有 HTTPS 文件源可用下方方式直接下载。

### 单机直连 HTTPS 文件服务

**试一次整曲下载**。在「下载与任务 → 音乐下载 → 导入已有下载 → 通过清单链接」粘贴[《落日回旋》清单地址](https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/3859ba67e141c691a24a939607727261cb4199fc/validation/harmonyos-v0.1.0/http-source/full.json)，令牌留空，点「读取并核对」。选歌后保存原文件，也可同时转为 ALAC 和 AAC。合成曲长 3 分 12 秒，无需登录或另装服务。已知曲目时长时，文件短了超过两秒会提示可能是片段。[整曲、短曲和中断恢复实测](../validation/harmonyos-v0.1.0/full-track.md)

最短路径是「下载与任务 → 音乐下载 → 导入已有下载 → 通过清单链接」。粘贴 [sample.json](https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/6a5fb383fb8cffa13e279bc4df0cdb1b8812196c/validation/harmonyos-v0.1.0/http-source/sample.json) 的 HTTPS 原始文件地址，令牌留空，点「读取并核对」。勾选《四个音符》，选择格式和输出位置后开始，完成时点「加入音乐库」。[图示和可复制的链接](../validation/harmonyos-v0.1.0/direct.md)

已有本地清单时也能手动指定服务器。

1. 已有 HTTPS 文件目录和远程清单时，在「下载与任务 → 音乐下载 → 导入已有下载」点「选择任务报告或清单」。远程清单可以由[工作台服务离线生成](service/README.md)，也可以先使用[两秒合成样例](../validation/harmonyos-v0.1.0/direct.md)。
2. 填入你核对过的 HTTPS 目录地址。私有文件服务如有要求，只输入该来源发放的访问令牌。点「核对可下载歌曲」，可中途取消。直连模式由原生应用完成检索和下载，不需要安装 Go 或运行 Linux。清单不会自行指定服务器。
3. 选歌、选格式和保存位置。先核对开头和声明长度，传输结束后再校验文件、音频规格与摘要。连接中断时可在本次会话重试。点「断开」后重新连接需要再次指定来源。令牌、地址和原始清单不写入设置。

### 在一台鸿蒙 PC 上接续旧下载

1. 将 Windows 或 macOS 工作台 0.4.1 的任务报告（`logs` 目录内的 JSON）和已完成的音频带到自己的鸿蒙 PC，音频可以放在外置盘。也可使用[精简成品清单](service/README.md)。报告可能有旧电脑路径，请自行保管。
2. 在「下载与任务 → 音乐下载 → 导入已有下载」点「选择任务报告或清单」，再点「选择成品目录」。也能选到专辑子目录。文件名和文件内容应与原记录一致。工作台只读取所选目录中的候选文件并核对内容，可以取消。
3. 选择歌曲或提交原链接。核对输出格式和目录后开始。完成后点「全部加入音乐库」即可一次导入本批成品。若旧记录仅有整张专辑的编号，可用专辑链接或歌曲名找歌。
4. 切换来源前点「断开」。重新启动后需要重新选择本次要用的报告和目录。此方式不需要 Linux、网络或配对。只有报告没有音频时，无法从报告恢复音乐。

[上游源码核查](docs/amdl-source-analysis.md) · [架构与限制](docs/amdl-architecture.md) · [接口约定](docs/task-api.md) · [本轮测试](../validation/harmonyos-v0.1.0/amdl.md)

## 独立安装 Navidrome

工作台只有一个主程序。只装 `entry-default.hap` 即可检索 Apple 目录、下载已有成品、转码和使用本地曲库。想连接自己的 Navidrome 服务器时再加装扩展，无需替换工作台。组件提供的是客户端，服务器由用户自行管理。

| 场景 | 操作和验证进度 |
| --- | --- |
| 开发设备或模拟器 | 在主程序之外单独安装 `navidrome-default.hsp`。点「扩展中心 → 刷新扩展 → 打开扩展」。API 20 和 26 模拟器均实测了加装和移除。下方工具需要 SDK 的 HDC 和 Python 3 |
| 鸿蒙 7 具备外部插件权限的 PC | 在「扩展中心」点「在线安装」查找本版本的官方插件。也可用「从文件安装」选同一批的 `mwbnavlocal.hsp`，或「通过链接安装」输入对应的 HTTPS 直链。系统接受后才能打开或单独卸载。当前 API 26 模拟器在系统安装时返回 `17700101`。真机和签名待验 |
| 应用市场分发 | 已实现按需安装请求、进度、首次响应超时和刷新。仅适用于经应用市场分发且具备相应能力的系统。项目尚未上架 |

[两代 PC 模拟器复测](../validation/harmonyos-v0.1.0/extension-simulator.md)记录了分包重装、市场调试、直链和在线安装的结果。目前已验证的安装方式仍是开发工具加装同批系统分包。应用内在线装卸尚未通过验收。

```sh
# 从开发包根目录执行，先安装主程序。多台开发设备时在子命令前加 --device 设备号
python3 -B tools/navidrome_module.py status
python3 -B tools/navidrome_module.py install release/navidrome-default.hsp
# 在应用内移除不再需要的保存连接，正常关闭窗口后再执行
python3 -B tools/navidrome_module.py remove
```

「在线安装」只会在点击时查找当前 `v版本号+harmonyos` 正式版，校验插件与对应的 `.sha256`。当前尚无公开的鸿蒙正式版，[扩展中心会说明原因](../validation/harmonyos-v0.1.0/extension-release.md)。不要把主程序、系统分包或 Windows 扩展 ZIP 当成独立插件。

同一时间只选一种安装方式。`navidrome-default.hsp` 属于工作台系统分包，`mwbnavlocal.hsp` 属于外部插件，不能互换。扩展开关用于停用并断开会话。分包卸载工具只操作 `navidrome`，不卸载主程序。

打开扩展后，开启 Navidrome，填写 HTTPS 主页和新建的 Navidrome API 密钥。默认只读。打开「允许修改」后可以收藏、评分和加入现有歌单。离开后断开，下次手动连接。如选择「保存连接」，工作台在本机系统保险箱保存一组地址和密钥。清除时请先断开再点「移除连接」并确认。卸载代码与删除已保存的连接是两个操作。[装卸实测和限制](../validation/harmonyos-v0.1.0/extensions.md) · [客户端验收](../validation/harmonyos-v0.1.0/navidrome.md)

## 当前可用

- 原生窗口有七页，支持跟随系统、红白浅色和红黑深色。Ctrl+1 到 Ctrl+7 切换页面，Ctrl+O 添加文件，Ctrl+Shift+O 扫描目录，Ctrl+P 播放或暂停。[两套主题实拍](../validation/harmonyos-v0.1.0/screenshots.md)
- 通过系统选择器或桌面拖放打开音频和文件夹。应用按系统方式安装，音乐库和输出目录各自授权。新目录可仅本次使用，也可指定一个默认库。断开后提示重连或选择其他目录，保留原有默认值，绝不静默切换输出路径。[存储与后台实测边界](docs/power-storage.md)
- **本地转码**接收一首、多首、目录，拖入时保留预设，只选本批，点击开始后才入队。WAV、FLAC、ALAC 互转，系统编码器可用时可导出 AAC-LC 和 MP3。支持重采样、位深、命名预设和整轨分轨。将一个 CUE 与明确授权的 WAV 或 FLAC 整轨一起拖入，先预览再开始。
- **标签与歌词**可把音频、LRC、TTML、PNG 或 JPEG 一同拖入。优先核对同目录和同名，冲突需手选。建议值来自歌词头、文件名或本地库的唯一对应版本，人工决定是否填入编辑稿。可以逐首核对并另存副本。已有封面、多值和手工修改受保护。[拖放验收](../validation/harmonyos-v0.1.0/desktop-input.md)
- 音乐库支持目录扫描、专辑、排序、筛选、试听、查重和复制归档。可启停曲库统计。支持系统分享，7.0 上按设备能力启用沉浸光感和碰一碰的触点验证。[跨设备实测条件](../validation/harmonyos-v0.1.0/harmonyos-7.md)
- **检查更新**在设置里手动运行，也可以打开「启动时检查更新」。只看项目公开的 `+harmonyos` 正式版，允许跳过某个版本。新版本可打开发行说明，安装仍由用户和系统完成。[更新验收](../validation/harmonyos-v0.1.0/updates.md)

## 已知边界

目前下载来源包括本机已有成品、直连 HTTPS 文件和独立的工作台服务。Apple 公共目录能检索和展示曲目，尚未接通账户登录、Wrapper 和从 Apple 取得整首音频。Navidrome 为选装模块，SFTP、SMB 和更新下载仍待接入。早期[独立实验](tests/companion/README.md)与本次主应用使用的服务不是同一协议。

两代 PC 模拟器仅使用合成数据。真机签名、扬声器实际听感、USB 热插拔、折叠形态、锁屏长任务和手机实际碰传仍需实体设备。大文件需要预留内置临时空间和目标目录空间。输出复制被强行中止后，请按任务记录检查未完成副本。

## 构建

在本目录执行。已验证 macOS ARM64 上的 DevEco Studio 26.0.0.865 及随附 HarmonyOS SDK 26.0.0.105。宿主还需 Python 3、curl、tar。还需可用的 make 和 C/C++ 命令行工具。首次联网准备约 14 MiB 的[开源依赖](docs/media.md)。已缓存源包可传 `--offline`，同时把 `MWB_SOURCE_CACHE` 设为三个原始压缩包所在目录。

```sh
export DEVECO_HOME="/Applications/DevEco-Studio.app/Contents"
bash tools/build.sh
```

若源码存放在 exFAT 卷，可将环境变量 `MWB_BUILD_ROOT` 设为同一外置盘上一个**专用空 APFS 目录**（可以是已挂载的 APFS 稀疏映像内目录），脚本将在那里隔离镜像源码、缓存、临时目录和构建输出。`project/` 是可重新生成的副本，每次构建同步源文件。不要指向用户原有项目。开发环境路径不写入版本库。

在单独的 `MWB_BUILD_ROOT` 中执行 `MWB_BUILD_MODE=app bash tools/build.sh --offline` 可生成未签名的 release 模式 APP、HAP、按需 HSP 和独立插件。脚本核对包名、模块、版本、权限、动态库及内置插件校验值。APP 内的 HAP 和 HSP 使用全量 `pack.info`，独立产物可只记录自身。脚本核对分发配置与其余成员字节。切换模式会替换该构建区的输出。APP 用于后续本地签名和分发流程验证，不能直接视为已签名用户安装包。

在专用副本执行完整的 `bash tools/build.sh`。它从 `navidrome/` 的同一份源码生成 `.deps/mwbnavlocal.har`、`.deps/mwbnavlocal.hsp`、`.deps/mwbnavlocal.hsp.sha256` 与主程序校验记录，再构建主程序和同包名的 `navidrome/build/default/outputs/default/navidrome-default-unsigned.hsp`。切勿混用调试包与 release 组件。后续若准备在真机测试已签名的外部插件，可在构建主程序时通过 `MWB_PLUGIN_PACKAGE` 提供该次插件的签名副本绝对路径。脚本先校对归档成员，再记录实际安装文件的摘要。签名材料始终留在本地。

使用 DevEco Studio 时，先在支持符号链接的源码目录执行一次上述完整构建，再打开相应工程目录同步项目（启用隔离构建时打开 `$MWB_BUILD_ROOT/project`）。设备管理器选择 HarmonyOS PC/2in1。调试包路径为 `entry/build/default/outputs/default/entry-default-unsigned.hap`。真机在本地为本应用配置签名，禁止提交证书、Profile、私钥、口令和带签名配置的 build-profile。没有项目所有者确认不打正式标签、不发行安装包。

### 保存本地开发包

`tools/package_dev.py` 在当前 Git 提交下创建开发目录、ZIP 和校验文件。分别把发布模式和调试模式构建保存到两个隔离的构建区。下面的 `RELEASE` 和 `DEBUG` 是各自的 `project` 目录。先核实构建与源码版本一致。还需 Git、Go、媒体原始源包和支持符号链接的临时目录，脚本不会联网发布。

```sh
python3 -B tools/package_dev.py \
  --app "$RELEASE/build/outputs/default/project-default-unsigned.app" \
  --release-plugin "$RELEASE/.deps/mwbnavlocal.hsp" \
  --debug-hap "$DEBUG/entry/build/default/outputs/default/entry-default-unsigned.hap" \
  --debug-hsp "$DEBUG/navidrome/build/default/outputs/default/navidrome-default-unsigned.hsp" \
  --debug-plugin "$DEBUG/.deps/mwbnavlocal.hsp" \
  --cache "$MWB_SOURCE_CACHE" --output "$OUTPUT"
```

本机打包时可将 `TMPDIR`、`GOCACHE`、`GOPATH` 和 `OUTPUT` 放在外置盘。保留每个插件旁的同名 `.sha256` 文件。工具从 APP 取出发布模式的两个组件，校对包内容和插件摘要，编译 ARM64 的 Linux 与 macOS 可选服务，附上对应源码、许可、验收记录和[快速使用说明](docs/development-kit.md)。既有输出不会被覆盖。

## 宿主回归

建议在支持符号链接的专用源码副本运行。先设置上文的 `DEVECO_HOME` 和 `MWB_SOURCE_CACHE`，再设置构建输出位置。首次运行工具链可能单独准备包管理器。`--offline` 作用于已校验的三份媒体源包。

```sh
export MWB_TEST_ROOT="$PWD/build/host-tests"
export MWB_REFERENCE_ROOT="$(git rev-parse --show-toplevel)"
export MWB_TEST_FFMPEG="$(command -v ffmpeg)"
MWB_LONG_TEST=1 bash tools/test.sh --offline
```

使用 Git 完整历史时，参考测试从两个固定发行提交提取纯函数。源码归档内没有 Git 历史时，请省略 `MWB_REFERENCE_ROOT`。独立 FFmpeg 只用于宿主回归，设备包不启动命令行程序。见[媒体构建及源包许可](docs/media.md)和[全套验证记录](../validation/harmonyos-v0.1.0/README.md)。

## 目录

| 目录 | 内容 |
| --- | --- |
| `entry/src/main/ets/core` | 领域模型、命名、预设、匹配、CUE、安全恢复、工作台状态 |
| `entry/src/main/ets/adapters` | 文件授权、播放、分享、窗口、偏好设置、任务队列和日志 |
| `entry/src/main/ets/pages` 与 `ui` | 桌面导航与 ArkUI 交互 |
| `entry/src/main/cpp` | C++17 媒体处理、平台编码器与 Node-API 边界 |
| `mwbkit` 与 `navidrome` | 公共控件、主题与 HTTPS 客户端，以及按需加载的 Navidrome 组件 |
| `tools` 与 `tests` | 构建、包检查、宿主回归以及独立的模拟器验证程序 |
