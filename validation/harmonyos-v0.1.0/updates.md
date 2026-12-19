# 鸿蒙独立更新提醒

2026-12-19 UTC。用 [GitHub Releases 列表](https://docs.github.com/en/rest/releases/releases#list-releases)和[分页规则](https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api)只读查询项目公开记录。只在用户手动点「设置 → 检查更新」或主动开启启动检查后发请求。启动检查默认关闭。无账号、无音乐信息、无全局 Latest 接口。

## 功能核对

- [Windows 0.4.1](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/src/app_updater.py) 和 [Mac 0.4.1](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/src/app_updater.py) 各自检查平台包和摘要。鸿蒙目前仅作**发行提醒**，允许用户打开对应仓库发行说明，不下载附件、不安装或替换应用。正式签发和分发需单独验证。
- 只接受项目内已发布的 `vX.Y.Z+harmonyos`，排除草稿、预发布、其他平台、旧双端合发和指向外站的地址。按三段数字比较并选最高版本，跨页寻找，每页 50 条，满 10 页仍未读完时提示列表不完整。用户可取消检查，限流和网络错误有独立提示。
- 关闭本次提示、跳过本版本、关闭自动检查相互独立。`harmonyos_update_reminder` 管启动检查，`harmonyos_skipped_release` 只跳过指定标签的自动提醒。手动检查仍会显示该版本。首次启动的本地说明另用 `harmonyos_last_seen`。

## 实测

| 环境 | 结果 |
| --- | --- |
| [主机规则测试](../../harmonyos/tests/releases.mjs) | `bash tools/test.sh --offline` 包含合成发行数据，覆盖平台、日期、草稿、预发布、分页、异常响应、数字顺序、可信链接、跳过和再次手动查询 |
| 公开数据 | 另用项目真实响应运行同一筛选。共 17 条，无鸿蒙正式版，本次一页读完。数量随时间变化 |
| [6.0.0.48 API 20](screenshots/updates20-check.png) | 未签名 debug HAP `adeb30261a960c39164871143f6eae2bf040d12c66d2a273189b897369714782` |
| [7.0.0.107 API 26](screenshots/updates26-check.png) | 未签名 release HAP `b945c62670b0338a24e35620121916b28916ff3ffae61a247388d761cfbd9743`，对应 APP `3c12d582af24f52e569fffb03df3da893e0a113d7afe9f77a6aeea99a4532c92` |

两台 PC 模拟器均在设置手动查询，显示「暂未发布鸿蒙 PC 正式版」。开启启动检查，关闭窗口确认进程退出，重新启动后检查开关已保存，自动得到相同结果。结束时关闭该选项。未创建测试发布。真实新版提醒、打开已发布鸿蒙页面、跨版本安装、签名和真机行为待验证。
