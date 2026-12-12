# Mac 0.3.4 双端正式构建复验

[构建源 b50f833](https://github.com/DSHwithdsh/music-workbench-portable/tree/b50f8337f05196c74ff8957ee0d885f462d31b85) · [Mac Actions](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/48994600570) · [Windows Actions](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/48994601205) · [Mac 文件和测试摘要](../../macos-v0.3/BUILD-STATUS.json) · [Windows 11 真机](../windows/v0.3.4-desktop.md)

304.2 替代[首次 Mac 发行 304.1](RELEASE-CHECK.md)。应用版本仍为 0.3.4，旧安装不会因为构建号变化再次弹窗。已安装 304.1 的用户需手动下载替换。

| 项目 | 结果 |
| --- | --- |
| Apple Silicon，macOS 15.8.3 | 源码和打包版各通过 279 项，零跳过。挂载 DMG、六页原生窗口、旧版系统材质和退出正常。 |
| 安装与共存 | 在 15.8.3 全新安装，在 27.0.1 与 0.3.3 共存。两台临时 Mac 从相同 DMG 提取的运行包摘要一致。安装收据各核对 1038 项。旧应用、运行镜像及隔离配置的摘要不变。 |
| 媒体 | 使用合成音频，fre:ac 编码和回执回归通过。两台 Mac 都验证了 WAV 和解码后的 Opus 播放、暂停、恢复及结束。 |
| 原生界面 | 检查搜索提示与表头不重叠，切换任务和服务日志、暂停与恢复滚动、复制内容均通过。首次启动测试读取实际打包日志，只显示 Mac 内容，同一版本再次启动不弹窗。 |
| macOS 27 文件系统 | 应用和音乐库位于 APFS、挂载的 exFAT 卷共四种组合，每组通过 279 项。验证退出后监控进程与内层挂载释放。 |

[搜索深色](b50f833/gui-smoke-discover-empty-dark.png) · [搜索浅色](b50f833/gui-smoke-discover-empty-light.png) · [日志深色](b50f833/gui-smoke-queue-dark.png) · [日志浅色](b50f833/gui-smoke-queue-light.png)

测试使用 GitHub 托管的原生 ARM Mac，未使用用户本地桌面。测试 PKG 仅用于独立路径安装，未验证两版同时写同一配置。未做主观听音、实体外置盘拔插、双屏拖放、VoiceOver 或真实账号在线下载。DMG 内应用使用 ad hoc 签名，未公证。Docker 安装结果与离线 ARM 服务回归分别记录。

Docker Desktop 安装包校验、签名和 ARM64 核验通过，临时 Mac 上引擎未就绪。独立 ARM Linux 离线服务测试通过。未将引擎启动或真实登录下载记为通过。
