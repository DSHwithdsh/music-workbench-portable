# macOS 0.4.3 候选版验收

**Apple Silicon · 构建 403.1 · 2026-12-30**　[打包源码 18a29d6](https://github.com/DSHwithdsh/music-workbench-portable/tree/18a29d6dc88749b8758222a0b7eba38eb72fd10e) · [Mac 更新内容](../../CHANGELOG-v0.4.3.md#apple-silicon-mac) · [验收明细](candidate.json) · [前期本地构建](LOCAL.md)

Mac 版已跟进 Windows 0.4.2 和 0.4.3 的适用改动，可从 0.4.1 直接升级。4 组 GitHub Actions 的 12 个验收任务均已通过。**尚未正式发布**，没有改动 Windows、主分支或公开的更新入口。

## 试用前

- 请用独立的 Mac 测试账户和测试曲库。应用即使放在不同目录，同一账户下也会共用配置和队列。
- 主程序可单独使用。需要智能歌单时，在「扩展中心」从本地选择 Navidrome 1.2.0 ZIP，核对新权限后启用。已有的连接和队列会保留。AI 默认关闭。只做歌单无需重装服务器或助手。
- [如何使用](../../macos-v0.3/Mac使用说明.txt) · [安装和恢复](../../macos-v0.3/Mac安装说明.txt)

**窗口实测**　[扩展中心](candidate-gui-extensions-dark.png) · [智能歌单](extension-tools-smart.png) · [歌单预览](extension-tools-smart-preview.png) · [搜索发现](discover-window-light.png) · [下载与任务](candidate-gui-queue-dark.png)

扩展中心和下载页来自 macOS 26 的打包应用，搜索页和智能歌单分别来自 macOS 26 和 15 的源码验收。搜索提示在列表中间，表头完整。任务页的日志区随深色外观显示。

## 这次测的是哪一份包

以下三个文件来自[同一次 GitHub Actions 构建](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52789958699)。下载构建产物后，主程序和扩展在 `MusicWorkbench-0.4.3-macOS-arm64/dist`，助手在 `Navidrome-1.2.0-Mac-features/assistant`。每个文件都有同名的 `.sha256`，请放在一起校验。不要混用前期本地包的校验文件。

| 文件 | 字节数 | SHA-256 |
| --- | ---: | --- |
| `MusicWorkbench-0.4.3-arm64.dmg` | 145,600,881 | `73b0e69a6ed1d81dbd1e7977d5c63607fbe19fba0d743e78f149431797abc4a3` |
| `mw-ext-navidrome-1.2.0-macos-arm64.zip` | 199,909 | `118c79cdf304d8ea1ac0415e299451d82a0976bf19d158b3917b64d1a0908e24` |
| `mw-nd-assistant-1.0.0-macos-arm64.zip` | 14,737,316 | `27125f0256afb1f542886321565d3ed2093b8deea6d4d090f18ac52bedb4e50b` |

内外层应用均通过严格签名检查，DMG 和应用内更新说明均只含 Mac 内容。扩展的清单及 14 个模块已逐一核对源码，助手 ZIP 已核对服务代码和依赖清单。

## 安装、升级和播放

以下各组有重复用例，按运行环境分别统计。完整回归中包含同名歌词选择和已有翻译、同步歌词保护。

| 环境 | 验收结果 |
| --- | --- |
| [macOS 15.8.3](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52789958699/job/163450229264) | 源码和打包应用各 315/315，离线子集 153/153，无跳过。挂载 DMG 后检查了七个页面、旧系统兼容界面和退出。 |
| [macOS 26.7.3](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52806426018) | 同一 DMG 通过 315/315。源码离线子集 153/153。原生歌词选择、深浅色控件、窗口最小化和恢复通过。 |
| [macOS 27.0.1](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52789958699/job/163488287514) | 应用与曲库各放在 APFS 和 exFAT 镜像，四种组合各 315/315。两种安装位置均验证七个页面、退出后进程结束和运行镜像卸载。 |
| [全新安装](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52789958699/job/163456430519)和[与 0.4.1 共存](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52789958699/job/163488287000) | 用 DMG 内层应用制作独立标识的测试 PKG，核对安装回执和文件清单。旧应用、运行镜像及测试设置摘要不变。两台临时 Mac 均完成 WAV、Opus 播放、暂停、恢复和结束。测试 PKG 不发行。 |
| [系统盘升级](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52789958699/job/163450229264)和[外置盘升级](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52806418664) | 在 APFS 和 exFAT 镜像上用 0.4.1 自带的更新助手替换应用、重启并保留旧版备份。扩展从 1.1.0 升至 1.2.0 时旧授权失效。重新授权后可复用原凭据、目标和暂停队列，恢复后仅入库一次。 |
| [中断恢复](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52789958699/job/163439885464) | 两种文件系统各做 8 组中断和重试测试。另用真实应用副本演练启动拦截、助手恢复、同版本重试和图形界面启动回执。新恢复逻辑适用于从 0.4.3 发起的后续更新。 |
| 实体 Mac，macOS 27.2.1 | 从相同 DMG 复制到系统 APFS 和实体 exFAT 卷，各通过 153/153 离线测试和工具自检。两处均验证替换间隙、替换后中断和旧版恢复。0.4.1 更新代码在外置盘上取消、重试并准备好新包，在覆盖前停止。未改动现有安装。 |

[旧客户端](candidate.json)使用模拟发布列表和真实候选文件。0.3.5、0.3.6、0.4.0、0.4.1 均会选中 Mac 包，不受 Windows 同号版本排序影响。后三版还验证了下载内容和失败拦截。0.4.3 不会提示重复更新。正式发布后仍需复查公开源。

## Navidrome 和智能歌单

- [扩展测试](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52789958699/job/163439885752)包含 25 项智能歌单用例。源码联测在真实回环服务器中建立 7 首合成歌曲，模拟 12 次 AI 请求，重用 4 条加密缓存，预览 3 首后保存 2 首。拒绝覆盖同名歌单，音频摘要全部不变。
- [打包后的工作进程](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52789958699/job/163450229264)重启后可读回测试钥匙串中的密钥。普通用户按已有标签筛选，选出 5 首、保存并回读 3 首。两个连接的配置相互隔离，未向模型服务发送请求。真实 fre:ac 完成 FLAC 与 AAC 编码，自动投递只发送 FLAC。
- [同批主程序、扩展和助手](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52806418664)完成服务安装、配对、传歌、备份、重启和撤销，移除服务后保留曲库和数据库。实体 Mac 从 exFAT 卷启动同一个助手，向系统盘和外置盘分别发送 1,027,689 字节的合成 FLAC，摘要一致，重复上传被拒绝。
- [回环 SMB](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52806433181)、SFTP 和本机文件夹均验证了传递、双向同步和冲突保护。预览后大量文件消失会阻止新增写入。局域网地址选择使用测试接口数据，未打开真实局域网监听或调整防火墙。
- [未安装和停用扩展](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52789958699/job/163439885928)分别观察 5 分钟，未加载扩展或拉起工作进程，未记录网络请求。源码另验本机服务器升级、备份与回滚。

## 范围和限制

- 主程序和助手使用本地签名，未经 Apple 公证。没有在本机桌面开窗或播放声音。图形交互及播放由 GitHub 临时 Mac 执行。
- 使用合成数据和临时钥匙串。未测试个人订阅、付费 AI、跨设备 NAS、物理断电或人工点击钥匙串授权及恢复提示。中断由专用测试程序模拟，恢复调用包内真实助手。
- 云端 Mac 已完成 Docker Desktop 安装和凭据助手检查，Docker 引擎未就绪，未在该机完成下载服务部署。[ARM64 服务](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52789958699/job/163400320081)在 Linux 上以合成输入完成离线验证。
- GitHub 早期部分作业未分配到执行器。另有两次运行超时。[macOS 26 首轮](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52806426018/job/163456756092)已完成界面检查，未生成完整回归报告。[macOS 27 首轮](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/52789958699/job/163456430444)在应用与曲库都位于 exFAT 时通过 315 项，换到 APFS 曲库后超时，测试镜像仍占用。以同份 DMG 复跑，未降低测试要求。两次超时的具体原因尚未确定。

## 复验方法

与 [Windows 0.4.3 源码](https://github.com/DSHwithdsh/music-workbench-portable/tree/7f6f172872cb794e7b132b0cdf08f2689b1fd51c)逐字节核对了 `nd_ai`、`nd_mix`、`nd_manage`、`nd_remote` 和 `nd_worker` 五个模块。智能歌单沿用 `mix` 操作，取消事件为 `cancel_action`。扩展 1.2.0 新增 `ai:metadata-opt-in` 权限。Mac 使用钥匙串和 launchd，局域网只监听用户确认的单个地址。

以下命令在仓库根目录运行。复验原包时只执行第一段。若产物已过期或源码有变化，先执行第二段，等新构建通过后，将第一段的 `run` 换成新编号并重新核对校验值。

```sh
ref=dev/macos-0.4.3
workflow=build-macos-v02.yml
run=52789958699
gh workflow run "$workflow" --ref "$ref" -f storage_probe=true -f launcher_runtime_run="$run"
gh workflow run "$workflow" --ref "$ref" -f glass_only=true -f preview_runner=macos-26 -f launcher_runtime_run="$run"
gh workflow run "$workflow" --ref "$ref" -f share_probe=true -f runner=macos-15 -f launcher_runtime_run="$run"
```

```sh
gh workflow run build-macos-v02.yml --ref dev/macos-0.4.3 -f runner=macos-15
```
