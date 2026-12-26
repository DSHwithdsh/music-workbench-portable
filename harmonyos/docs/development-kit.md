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

## 用 openEuler 查 Apple 目录和取整曲

希望先在 Linux 保存文件、之后断网再交给工作台时，可使用下面的命令。先完整解压开发包，在其中打开 openEuler ARM64 终端。以下两步使用不同的歌曲。

1. 这条命令向 Apple 公开目录查询美国区《Nocturne》。只显示编号、标题、艺人和时长。程序不要求 Apple 账号，也不会保存试听片段。

```sh
bash service/start.sh --lookup-apple --apple-link 'https://music.apple.com/us/song/id/531446365'
```

2. 这条命令从工作台项目的 GitHub 目录取合成曲《落日回旋》。请将目标改成自己有写权限的新文件夹，可位于外置盘。完成后该目录内有 FLAC 和一份只包含相对位置、曲目信息及校验值的 `catalog.json`。

```sh
bash service/start.sh --fetch-to ./我的测试曲 \
  --catalog-url 'https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/3859ba67e141c691a24a939607727261cb4199fc/validation/harmonyos-v0.1.0/http-source/full.json'
```

若自己的 HTTPS 文件清单提供完整歌曲和 Apple 歌曲编号，可在第 2 条命令末尾加 `--apple-link '分享链接'` 选歌，另加 `--lookup-apple` 联网核对单曲或专辑时长。查不到对应文件就停止。当前没有 Apple 整曲文件接口。可用下一节的连接方法将已保存的歌曲交给鸿蒙。

```sh
bash service/start.sh --share ./我的测试曲 --catalog ./我的测试曲/catalog.json
```

## 在鸿蒙电脑上运行可选下载服务

直接使用上面的清单链接时可以跳过这节。想通过同一台电脑上的 Linux 服务管理来源时，打开「下载与任务 → 音乐下载 → 本机服务设置」。应用不会自行安装或关闭融合开发引擎。

1. 按华为的[安装说明](https://consumer.huawei.com/cn/support/content/zh-cn16114629/)准备融合开发引擎与个人 Linux 账户。鸿蒙 7 在引擎「设置 → 可选功能」启用 localhost 转发，新增 TCP 17890。使用外网清单还要确保 Linux 可以上网。参见[文件共享和网络设置](https://consumer.huawei.com/cn/support/content/zh-cn16114638/)。
2. 将开发包完整解压。在引擎里让 Linux 能读取解压目录。用普通账户打开 openEuler ARM64 终端，进入包含 `SHA256SUMS` 的目录。先运行 `bash service/start.sh --check` 检查开发包内的程序和测试曲，不启动监听。
3. 按下表选择一种用法。保持终端开启。启动器只把程序和必要的样例暂存在 Linux 个人目录，退出时清理。个人目录至少留出 32 MiB，另需考虑系统和引擎自身占用。

| 想做什么 | 在解压目录运行 |
| --- | --- |
| 只传送随包的合成曲《落日回旋》 | `bash service/start.sh` |
| 使用自己准备的音乐目录，包含子目录 | `bash service/start.sh --share ./Music` |
| 通过服务读取在线清单 | `bash service/start.sh --online`，按提示粘贴上方的 HTTPS 地址或自己的清单直链 |

4. 在 10 分钟内选择终端显示的 `MWB-Link-…json`，点「检查连接」。如果解压目录只读，终端会改为显示一行以 `MWB2.` 开头的公开文本。在工作台点「粘贴连接文本」，粘贴这一行并点「读取并检查」。想主动使用文本，可在 `start.sh` 后、来源参数前加 `--text`。两种方式都要核对指纹，再输入当前六位配对码。配对码两分钟换一次。请勿分享配对码、终端日志或账号信息。
5. 配对后勾选歌曲，确认输出格式和保存位置。完成后点「断开并停止」或关闭工作台。终端仍在运行时可按 Ctrl+C 停止。服务异常退出会尝试重启，最多两次。重启后需要新的连接信息和配对码，旧任务不能跨会话续传。

此方案已经用独立 openEuler 和鸿蒙 PC 模拟器验证，使用了开发端口转发。华为真机上的共享目录、系统转发和休眠仍待验证。找不到系统转发选项时，仍可用原生 HTTPS 直连、普通配对或本地报告。Apple 公开检索能找到歌曲资料，实际可保存的歌曲取决于所选来源是否提供完整文件。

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
