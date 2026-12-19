# 桌面界面实拍

2026-12-19，官方 2in1 API 26 模拟器。取自系统截图，以实际窗口边界裁剪至 2090 × 1394，保留原生标题栏。曲目、图片和目录来自[合成素材脚本](../../harmonyos/tests/make_fixtures.py)，两个主题均通过“设置 → 外观”切换。调试包 SHA-256 为 `3949478a6fe350a1ff2dfad3719bf54eb003d0144dde6e25fa63d3d4534ad0a3`。下表 14 张均来自同一候选包。表后的流程截图取自对应功能验收轮次，两个系统同一调试包的复测截图见[复测记录](candidate.md)。

| 页面 | 浅色 | 深色 | 图中操作 |
| --- | --- | --- | --- |
| 搜索与发现 | [红白](screenshots/search-light.png) | [红黑](screenshots/search-dark.png) | 搜索“海岸线”，两首本地曲目 |
| 下载与任务 | [红白](screenshots/tasks-light.png) | [红黑](screenshots/tasks-dark.png) | 两项本地转码完成，网络下载状态为未接入 |
| 本地转码 | [红白](screenshots/convert-light.png) | [红黑](screenshots/convert-dark.png) | 5 首中 2 首可按当前参数转 FLAC |
| 标签与歌词 | [红白](screenshots/tags-light.png) | [红黑](screenshots/tags-dark.png) | 已有封面、多值艺人和内嵌歌词 |
| 音乐库 | [红白](screenshots/library-light.png) | [红黑](screenshots/library-dark.png) | 选中“潮汐”，试听已暂停 |
| 扩展中心 | [红白](screenshots/extensions-light.png) | [红黑](screenshots/extensions-dark.png) | 曲库统计已启用，未开放服务标注状态 |
| 设置 | [红白](screenshots/settings-light.png) | [红黑](screenshots/settings-dark.png) | 默认音乐库和输出目录相互独立 |

## 关键流程

- [首次设置](screenshots/default-library.png) · [音乐库断开](screenshots/library-disconnected.png) · [临时使用或改为默认](screenshots/switch-library.png) · [输出目录变化](screenshots/output-blocked.png)
- [自定义预设](screenshots/audio-options.png) · [参数转换](screenshots/dsp-jobs.png) · [意外退出](screenshots/interrupted.png) · [离线任务核对](screenshots/offline-recovery.png) · [恢复结果](screenshots/recovered.png)
- [转码批次](screenshots/drag-transcode.png) · [拖入目录](screenshots/drag-folder-transcode.png) · [分轨](screenshots/drag-cue.png) · [标签与封面](screenshots/drag-tags.png) · [同名冲突](screenshots/drag-conflict.png) · [歌词候选](screenshots/drag-choice.png)
- [沉浸光感](screenshots/immersive-settings.png) · [系统分享](screenshots/system-share-panel.png) · [准备碰传](screenshots/knock-ready.png) · [等待接收](screenshots/knock-receive.png)
- [API 20 试听 ALAC](screenshots/api20-alac.png) · [API 20 音乐库断开](screenshots/api20-disconnected.png) · [独立通信验证程序](screenshots/loopback-verified.png)
