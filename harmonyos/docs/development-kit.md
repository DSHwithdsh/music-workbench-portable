# Music 工作台 · HarmonyOS PC 0.1.0 开发包

此包用于鸿蒙 PC 开发和模拟器测试。未签名，尚未通过真机验收。`release` 是发布模式构建，`debug` 用于调试。两个目录各自成套，平时只选一套。

## 先启动工作台

1. 在 DevEco Studio 的设备管理器启动 HarmonyOS PC 模拟器。当前应用面向 ARM64 的 2in1 设备，最低 API 20，目标 API 26。
2. 在开发包根目录打开终端，确认能运行 SDK 的 `hdc`。以下命令以仅连接一台专用开发设备为例。若设备中已有需要保留的工作台，请先使用独立的模拟器。
3. 只安装主程序即可使用下载和本地功能。`.app` 是后续签名和分发使用的归档。

```sh
hdc list targets
hdc install release/entry-default.hap
hdc shell aa start -a EntryAbility -b io.github.dshwithdsh.musicworkbench
```

首次可以跳过引导。工作台和设置放在内置盘，音乐库和输出位置可选择已授权的外置盘。

## 不用登录就能试整曲下载

打开「下载与任务 → 音乐下载 → 导入已有下载 → 通过清单链接」。粘贴下面的清单地址，令牌留空，点「读取并核对」。

```text
https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/3859ba67e141c691a24a939607727261cb4199fc/validation/harmonyos-v0.1.0/http-source/full.json
```

选《落日回旋》，勾选「原文件」，需要时加选「ALAC · M4A」和「AAC-LC 256k」。选一个空文件夹，点「开始下载」，完成后点「加入音乐库」。整首长 3 分 12 秒。可将原文件与开发包里的 `sample/rondo.flac` 逐字节比较。样例由程序合成，下载来自项目公开目录。无需账号、额外服务或 Navidrome。

## 两秒钟的快速检查

「下载与任务 → 导入已有下载 → 通过清单链接」，粘贴下方链接，令牌留空，点「读取并核对」。选《四个音符》，选择原文件、FLAC 和 AAC-LC，指定新的空文件夹，开始下载。完成后点「加入音乐库」。

```text
https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/6a5fb383fb8cffa13e279bc4df0cdb1b8812196c/validation/harmonyos-v0.1.0/http-source/sample.json
```

`sample` 中有同样的合成音阶和清单。离线时可从「添加文件」直接打开 WAV，在「本地转码」制作 FLAC。Apple 目录检索、已有下载报告、直连文件和工作台服务可分别使用。当前尚未接通从 Apple 直接取得整首音频的流程。

## 按需加装 Navidrome

两种组件只需选一种。客户端用于连接自己的服务器，不会安装 Navidrome 服务器。

**已在两代模拟器测通的方式**是单独加装系统分包。开发机需有 Python 3 和 HDC。点「扩展中心 → 刷新扩展 → 打开扩展」，再启用 Navidrome。

```sh
python3 -B tools/navidrome_module.py status
python3 -B tools/navidrome_module.py install release/navidrome-default.hsp
```

保留开发包根目录的 `SHA256SUMS`。工具会据此核对所选分包，避免混入相同版本号的其他构建。临时停用直接关闭扩展开关。如果要删除已保存的地址和密钥，先断开并点「移除连接」。如要卸载分包，正常退出工作台后执行下方命令。多台设备时在操作名之前加 `--device 设备号`。

```sh
python3 -B tools/navidrome_module.py remove
```

**鸿蒙 7 应用内安装**使用独立插件 `mwbnavlocal.hsp`。扩展中心提供在线安装、从文件安装和通过链接安装。在线方式需要配套的鸿蒙正式发行附件，目前尚未发布。模拟器的外部插件服务返回 `17700101`。设备允许时才可通过这条路径安装或卸载。请勿将系统分包、独立插件和 Windows ZIP 混用。

**应用市场按需安装**还在调试。未签名开发包可以用上面的命令加装分包。测试市场分发时需要为主包与分包配置同一调试签名及版本。市场没有回应时，工作台会在 10 秒后提示，30 秒后停止等待。这不会取消系统已经接手的任务，请先刷新扩展查看结果。

## 其他文件

- `service` 中是自有成品目录的可选 AMDL 服务，目标分别为 Linux ARM64 和 macOS ARM64。可在相应环境运行 `--help`。原生主程序不需要启动它们就能读取公网样例。
- 源码 ZIP 内有 `harmonyos/README.md`、`harmonyos/service/README.md`、`harmonyos/HANDOVER.md` 和 `validation/harmonyos-v0.1.0/extension-release.md`。源包和构建方式见 `harmonyos/docs/media.md`。`third-party` 中的原始归档可作为离线媒体源缓存。
- `SHA256SUMS` 记录包内其余文件的摘要。macOS 可在解压目录执行 `shasum -a 256 -c SHA256SUMS`。请保留整套文件，签名或替换独立插件后需要配套重建主程序。
