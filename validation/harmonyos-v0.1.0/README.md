# Music 工作台 · HarmonyOS PC 0.1.0 开发验收

2026-12-26 补充了 [openEuler 取歌、Apple 公开目录及双系统收取整曲](openeuler-fetch.md)。[逐项校验值](openeuler-fetch.json)只涉及合成音频。Apple 整曲文件和鸿蒙 PC 真机均未验收。

2026-12-20 UTC，开发分支 `dev/harmonyos-0.1.0`，起点 `origin/main@0f78ed2`。当前主应用的[Apple 检索和 AMDL 下载验收](amdl.md)包含双系统测试、音频校验和已知限制。[早期本地功能候选包](candidate.md)使用另一份离线 HAP。可从[七页双主题实拍](screenshots.md)开始，或查阅[技术评估](../../harmonyos/docs/feasibility.md)、[三端对照](../../harmonyos/docs/parity.md)与[构建说明](../../harmonyos/README.md)。

| 证据层级 | 已执行 | 边界 |
| --- | --- | --- |
| 源码与宿主 | 检查 Windows `95dc59f` 和 macOS `964782a` 正式版，移植并对照 207 项原有规则和 66 项下载样例。C++ 与 TypeScript 回归通过 | 不代表鸿蒙设备性能 |
| 工程与交叉编译 | DevEco Studio 26.0.0.865，HarmonyOS SDK 26.0.0.105，Hvigor 调试构建与 HAP 检查通过 | `2in1`、`arm64-v8a`，最低 API 20，编译和目标 API 26。无签名 |
| 官方 2in1 模拟器 | HarmonyOS 6.0.0.48 API 20 与 7.0.0.107 API 26 安装、启动和处理合成音频。分别查阅[主应用下载记录](amdl.md)与[离线同包记录](candidate.md) | 21 至 25 未逐版运行，两台均为虚拟设备 |
| 真机 | **未验收** | 尚缺授权开发者身份、匹配应用和设备的调试证书与 Profile、可调试的鸿蒙 PC。手机碰传、硬盘热插拔、折叠屏与锁屏等需另配实物 |
| 分发 | 仅供本地开发与模拟器复现 | 未签发、未发布、未改变任何平台的 Latest。首发需项目所有者确认 |

## 分项记录

- [本机服务设置、独立 openEuler、只读目录、整曲中断恢复和自动退出](desktop-service.md)

- [整曲下载与播放 · 3 分 12 秒公网原件、断点续传和短片段识别](full-track.md) · [可直接粘贴的合成曲清单](https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/3859ba67e141c691a24a939607727261cb4199fc/validation/harmonyos-v0.1.0/http-source/full.json)
- [Navidrome 双系统装卸、在线故障和应用市场复测](extension-simulator.md) · [早期开发包与附件核对](extension-release.md) · [独立安装 Navidrome、停用与移除](extensions.md) · [双系统直连清单](direct.md)
- [Navidrome · 分库查询、收藏、评分、歌单和本机保存](navidrome.md)
- [当前主应用 · 引导、Apple 曲库、批量下载、续传、取消和本地处理](amdl.md) · [音频摘要](amdl-media.json)
- [原生 HAP 公网直连和两秒样例](direct.md) · [导入旧下载](archive-local.md) · [两端任务报告](amdl-reports.md) · [HTTPS 断点续传和文件核验](https-downloads.md) · [独立更新提醒](updates.md)
- [早期独立 openEuler 服务与 API 26 模拟器联合验证](companion.md) · [真机复测步骤](../../harmonyos/tests/companion/README.md)
- [两个正式版的 35 个 Python 函数与 openEuler ARM64 原版离线测试](reuse.md)
- [工具链与三方库交叉编译](toolchain.md) · [API 20 分轮测试](emulator-20.md) · [API 26 分轮测试](emulator-26.md)
- [无损编解码与 CUE](audio-core.md) · [ALAC](alac.md) · [采样率与位深](dsp.md) · [系统 AAC 和 MP3](system-codecs.md) · [AAC 播放时间](aac-playback.md)
- [标签、歌词和封面副本](tag-copies.md) · [查重与归档](organize.md) · [跨窗口拖放与标签建议](desktop-input.md)
- [存储与输出保护](storage.md) · [窗口、后台和恢复](lifecycle.md) · [音乐库与后台设计](../../harmonyos/docs/power-storage.md)
- [沉浸光感、分享和碰传](harmonyos-7.md) · [独立 HTTPS 验证包](loopback.md) · [AMDL 与融合开发引擎评估](../../harmonyos/docs/amdl-local.md)

各分项保留开发中的中间版本、失败及修复记录。早期主窗口包为 1,403,685 字节，修复交叉编译器的未使用参数告警后构建成功。首轮桌面尚未就绪，`aa start` 返回 10106102，等待桌面就绪后启动正常。历次调试包及独立探针的 SHA-256 各不相同，请按各轮具体摘要复测。

## 真机验收清单

1. 在开发者本机配置调试签名，复核实际应用身份、设备授权、系统补丁、CPU、SDK 和签名后的包摘要。确认应用按系统默认存储安装，首次启动、正常退出、重启、窗口最小化及恢复、缩放、触控与折叠状态符合预期。
2. 使用合成曲库分别验证内置盘和用户授权的外置盘。测试冷启动离线、播放和导出时移除、错误同名目录、撤权、仅本次换库、重新设默认和原盘恢复。核实无误写或静默转存，保留原件和有效的已完成副本。
3. 实听输出，检查硬件编解码、文件管理器拖入、锁屏与休眠、低存储下的恢复。分别记录长任务用时、峰值内存、缓存与目标盘占用。
4. 用兼容手机测试真实近场传输与拒收。融合开发引擎与联网实验单独验收，不使用真实账号、私有音乐或生产服务。仅记录去标识化结果，不提交设备标识、凭据或签名材料。
