# HarmonyOS 7 专项验证

2026-12-19，HarmonyOS 7.0.0.107 SP8，API 26，ARM64 PC/2in1 模拟器。工程的编译版本与目标版本均为 26.0.0，兼容下限为 6.0.0(20)。[版本对应关系](https://developer.huawei.com/consumer/cn/doc/doccenter-release-notes/upgrade-adaptation)与[跨版本调用](https://developer.huawei.com/consumer/cn/doc/harmonyos-releases/arkts-api-compatibility-warning-elim/)以华为文档和当前 SDK 为准。

## 沉浸光感

[启用说明](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-Guides/arkts-immersive-light-sense-enable/)和[组件适配](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-Guides/arkts-immersive-light-sense-component-adaptation/)对生效区域有要求。[Immersive.ets](../../harmonyos/entry/src/main/ets/adapters/Immersive.ets)先判断 API 版本，再通过 [uiMaterial](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-references/arkts-apis-uimaterial/) 检查设备与应用支持。在播放位置、试听音量、格式、排序、编码预设上使用原生材质。下拉按钮使用超薄材质和红色交互反馈，菜单使用厚材质。侧栏、日志、歌曲表格使用常规背景，避免逐行叠加滤镜。动效与渲染强度由设备和系统决定。

| 测试 | 观察 |
| --- | --- |
| [系统支持与开关](screenshots/immersive-settings.png) | 能力检查为真，出现可操作的开关。关闭后正常关窗并重新启动，仍显示「已关闭」。开启后恢复。 |
| [深色](screenshots/immersive-filter-dark.png)和[浅色](screenshots/immersive-filter-light.png) | 下拉菜单能透出下方选中行的颜色，标题、选项均可读。选择 FLAC 后显示 2 首。 |
| [同窗口关闭效果](screenshots/immersive-disabled.png) | 设置为 `Material.empty`，菜单恢复实色。红色操作、进度条和选中项仍保留。 |

开关重启测试使用 HAP `1c6d278291b5a51405338f6db119ac6738efe7208f319693e71beef67ad57476`，筛选测试使用 `6f059770f60e9225dc4e9cf0c1b7f418d129d3873de51f3d68af3ebc33a9b4a9`，截图使用补齐 `apiAvailable` 分支保护后的 `95a8980fd7461b89d2ff9fe36af3c02f52549b670b7f63eb325b84cc3f947d35`。没有测量真机帧率、GPU 功耗或逐种硬件档位。

## 碰一碰发送与系统分享

华为[碰一碰文件分享](https://developer.huawei.com/consumer/cn/doc/best-practices/bpta-application-knock-file-share/)区分窗口级文件分享与 26.0.0 的触点定位。普通 PC 发送的窗口注册从 6.0.0(20) 即已提供。使用 [Share Kit](https://developer.huawei.com/consumer/cn/doc/harmonyos-references/share-harmony-share/) 的窗口 ID、sendOnly、knockShare、share、reject、off，API 26 多读取 getInfo().coordinate。若有触点，需命中屏幕像素坐标下的曲目卡片。没有触点的普通模式仅响应该窗口的已确认曲目。真正跨设备传输需满足[手机与电脑准备条件](https://consumer.huawei.com/cn/support/content/zh-cn16073771/)，包括支持的硬件、系统开关和相同华为账号。两台 PC 互碰不属于本项。

- [分享单曲](screenshots/share-single.png)始终显示一个确定的文件名、格式、时长和大小。不读取批量勾选集。仅允许可验证的本地 WAV、FLAC、MP3 和 M4A（AAC/ALAC）。点击「碰一碰发送」才开启一次最长 60 秒的窗口监听。[等待状态](screenshots/knock-ready.png)显示倒计时，可主动停止。
- 来源与暂存使用独立文件描述符。复制前、后检查来源身份，逐块读取，SHA-256 复核副本。等待取消、失焦、离开页面、切歌或断开时注销并移除未交付的临时副本。系统接手后保留私有副本最多约半小时供接收方读取。进程被终止时下次启动复查剩余清理时间。系统面板拉起、请求提交、接收端已经保存是三个不同的状态。
- 宿主规则回归覆盖错误窗口、过期、重复使用、换盘、替换来源、越界、非法文件类型和非本地 URI。没有使用个人文件或向外部设备发送测试数据。

### 模拟器结果

早期自定义弹窗没有绑定组件上下文，首次点击时退出。改用闭包并反复开关验证。直接将已授权目录下的用户文件 URI 转交系统时，WAV 与 FLAC 均报 1003702002，分享服务记录 URI 代理授权失败及接收 URI 为空。按[应用文件分享](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/share-app-file)和[系统分享](https://developer.huawei.com/consumer/cn/doc/harmonyos-references/share-system-share)用本应用私有临时副本 URI、正确音频 UTD 以及桌面锚点。没有申请共享目录的代理授权。

- HAP `3586a5adebb368f32f12db69038c9e00c0c11d1b782d56367904902787b781d7`。5 首全勾选，当前曲为「01 - 晨光 #1 & 100%.wav」。[真实系统分享面板](screenshots/system-share-panel.png)仅展示这一个 WAV，显示 5.29 MB。通过系统「另存为」保存至独立的 MWB-Shared 合成目录，取回文件 5,292,044 字节，cmp 相同，SHA-256 均为 `3b736dda089c0d017338ec5f1b259ebcedf234d4844d7e079c2edf4c76e3d092`。
- 同包在「潮汐.flac」的确认页点击发送，窗口注册未抛错，倒计时从 60 递减。移走合成目录触发音乐库断开并关闭等待，放回原目录重新连接后能再次登记。未触碰手机，60 秒后[等待结束](screenshots/knock-timeout.png)，没有自动发送或再开启。另测手动停止和再次进入。真机触点精度、跨设备传输、接收字节及账号条件未验。
