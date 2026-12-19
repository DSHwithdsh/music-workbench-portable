# 桌面界面实拍

2026-12-19，官方 2in1 API 26 模拟器。取自系统截图，以实际窗口边界裁剪至 2090 × 1394，保留原生标题栏。曲目、图片和目录来自[合成素材脚本](../../harmonyos/tests/make_fixtures.py)，两个主题均通过“设置 → 外观”切换。调试包 SHA-256 为 `41a764d8a286b9091fd3f1fc59ab7a1ea1f3db91d299cb446acfa1a8d17a982c`。后续小版本布局可能调整。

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
