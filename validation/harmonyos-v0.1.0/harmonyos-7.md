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
