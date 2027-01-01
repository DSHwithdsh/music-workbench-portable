# macOS 0.4.4 正式版验收

**Apple Silicon · 构建 404.1 · 2027-01-01**　[正式发布页](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.4%2Bmacos) · [源代码 8b82eac](https://github.com/DSHwithdsh/music-workbench-portable/tree/8b82eac4ca455467d22f61ad4fba69803ca0e517) · [校验清单](../releases/v0.4.4+macos.json) · [验收明细](release.json)

发布标签 `v0.4.4+macos` 指向[正式构建](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53142847109)使用的提交。发行文件与[候选版验收记录和界面截图](https://github.com/DSHwithdsh/music-workbench-portable/blob/078494c735455a48de216e315003ea3e3a46e534/validation/macos-v0.4.4/README.md)对应的文件相同。未重新打包，也未替换旧版附件。

## 下载核验

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| [MusicWorkbench-0.4.4-arm64.dmg](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bmacos/MusicWorkbench-0.4.4-arm64.dmg) | 145,684,173 | `b43ecde3e188e89fb371d43338ecd94dc71621d15fc145151d7d880fe0172ec8` |
| [mw-ext-navidrome-1.2.0-macos-arm64.zip](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bmacos/mw-ext-navidrome-1.2.0-macos-arm64.zip) | 203,135 | `12fc1612502f52786206e97d258b5d903e06698ff6d34bf4d65c163208e2f80a` |
| [mw-nd-assistant-1.0.0-macos-arm64.zip](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.4%2Bmacos/mw-nd-assistant-1.0.0-macos-arm64.zip) | 14,736,648 | `3ef40b6f000c464b1417c64e0b6026a8705a7eb0e44612bd65010b7d60e20e5e` |

三个文件都附同名的 `.sha256` 文件。匿名下载全部六个公开附件，逐项核对 GitHub 摘要、文件长度、校验文件内容和实际文件摘要，全部匹配。可在仓库根目录复验。

```sh
python3 tools/verify_release.py validation/releases/v0.4.4+macos.json --download
```

## 更新检测

- 匿名读取 GitHub 实际发布列表，用各版本的更新代码检查。Mac 0.3.4、0.3.5、0.3.6、0.4.0、0.4.1 和 0.4.3 候选版均能找到本版 DMG。0.4.4 显示已是最新版。
- 实际运行 0.4.1 的下载逻辑，中途取消后重新下载，下载进度持续增加，结果与本版安装包逐字节一致。0.4.4 从正式发布页下载扩展后默认停用，手动启用及停用均通过。
- Windows 0.3.4 至 0.4.4 的 10 个版本均指向 [Windows 0.4.4](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.4%2Bwindows)，同版不重复提醒。检查范围限于更新器选择逻辑。GitHub 全局 Latest 保持 Windows 0.4.4。发布前的 17 个正式版及其附件清单未变。

## 公开版原位升级

[GitHub Actions 作业 164621034398](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53158730048/job/164621034398) 在临时 Apple Silicon Mac 上从 0.4.1 正式版升级，使用公开更新列表、正式下载链接和原版本自带的更新助手。

- 旧客户端找到了 0.4.4，下载的 DMG 与同批构建完全一致。安装在 exFAT 测试卷上的应用完成原位替换，自动重启，旧版备份、设置和测试音乐均保留。
- Navidrome 扩展从 1.1.0 升至 1.2.0，原授权失效，连接、目标和暂停队列保留。使用合成测试凭据重新授权后，暂停任务恢复一次。未模拟用户点击系统钥匙串授权窗口。
- 同一批服务器助手通过配对、上传、拒绝覆盖、备份、重启和撤销检查。卸载后数据库和测试音频保留。

此前尝试及原因见[第 1 次](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53158730048/job/164614182667)、[第 2 次](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53158730048/job/164620223913)。首次作业未获分配 GitHub 托管 Mac，尚未执行测试就被取消。第二次通过了旧版下载和磁盘检查，读取 0.4.4 公开元数据时 GitHub 返回匿名请求限流（HTTP 403）。重跑沿用原标签、构建及匿名验收条件。

## 构建验证

- 四组工作流的 12 个作业通过。源码及打包应用各通过 366 项，离线测试 202 项。macOS 26.7.3 的原生界面、macOS 15.8.3 的兼容界面、macOS 27.0.1 的四种应用与曲库磁盘组合均通过。
- 实体 Mac 的 APFS 系统盘和 exFAT 外置盘各通过 202 项打包后离线测试。另验收了标签异常退出恢复、缓存清理、歌词复制冲突和 117 项媒体回归。播放、界面及安装测试使用临时云端 Mac。
- 在「扩展中心」更新组件后请重新启用。使用过 0.4.3 的用户也需要更新同名组件。[安装和恢复说明](https://github.com/DSHwithdsh/music-workbench-portable/blob/8b82eac4ca455467d22f61ad4fba69803ca0e517/macos-v0.3/Mac安装说明.txt) · [服务器助手说明](https://github.com/DSHwithdsh/music-workbench-portable/blob/8b82eac4ca455467d22f61ad4fba69803ca0e517/macos-v0.3/tools/navidrome_assistant/README.md)

## 范围和限制

- 主程序和助手使用本地签名，未经 Apple 公证。PKG 仅用于隔离安装和共存测试，公开安装包为 ARM64 DMG。
- 云端 Mac 已验证 Docker Desktop 安装和凭据助手。Docker 引擎未就绪，未在该机完成下载服务部署。[Linux ARM64 服务](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/53142847109/job/164564313925)通过离线启动检查。未使用真实订阅、付费 AI 或跨设备 NAS，未进行实际断电试验。
- 重试转码时，若刻意截短的歌词恰好与原文开头逐字节一致，仍会按中断副本补齐。需保留短版时请另存。

## 构建前后对照

[原始候选记录](candidate.json) · [正式发布说明](RELEASE-NOTES.md) · [浅色存储页](gui-smoke-forms-storage-light.png) · [深色存储页](gui-smoke-forms-storage-dark.png) · [音乐库](gui-smoke-library-native-tracks.png) · [搜索结果](gui-smoke-discover-empty-dark.png) · [任务日志](candidate-gui-queue-dark.png) · [智能歌单](extension-tools-smart-preview.png)
