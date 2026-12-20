# Navidrome 客户端与本机凭据

这里记录 `a8ec2ec` 的首轮验证。现已改为[一个主程序和独立扩展](extensions.md)，无需替换主程序。

测试从 2026-12-19 UTC 开始。开发电脑使用 RC20，未访问个人服务器。运行 [Navidrome v0.65.0](https://github.com/navidrome/navidrome/releases/tag/v0.65.0) 的 macOS ARM64 发行文件，核对下载归档 SHA-256 为 `f3a4adaa00c983876dff05eca9565a2cf603d067a80d8d5f01fe96af269c8243`。仅绑定宿主回环地址，用临时目录、合成 FLAC、专用临时用户和 API 密钥。关闭第三方服务、分享和统计。所有回读均限测试曲库。

## 操作与边界

- 从「扩展中心」启用。填写包含路径前缀的 HTTPS 主页和 Navidrome API 密钥。检查服务类型和 [OpenSubsonic 扩展](https://www.navidrome.org/docs/developers/subsonic-api/)，确认同时提供 [apiKeyAuthentication](https://opensubsonic.github.io/docs/extensions/apikeyauth/) 和 [formPost](https://opensubsonic.github.io/docs/extensions/formpost/) v1 后才发起带密钥的请求。首个探测不带密钥，之后使用表单正文。禁用跳转，不保存密码，不使用旧版密码登录。测试覆盖 0.65.0 生成的密钥格式。
- 按可见音乐库使用 [search3](https://opensubsonic.github.io/docs/endpoints/search3/)，每页 12 首。显示收藏、评分和已有歌单。启用本次「允许修改」才能写入。写收藏与评分后读回单曲。加入歌单前后都读取成员，发现已有时跳过。多客户端并发修改仍可能冲突。写失败或结果不明确时由用户刷新核对。浏览歌单和收藏需读取全部成员，单次响应限 2 MiB。
- 「保存连接」经用户选择，地址和密钥作为一个条目存入 [Asset Store Kit](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-references/js-apis-asset/)，仅本机解锁时可用，不同步，不覆盖另一条连接。无此能力时只支持当前会话。离开扩展页或停用时断开，不保留编辑状态。仅启用开关写入该模块的偏好。移除本机记录不会撤销服务端密钥。
- 尚未覆盖远端试听、创建歌单、上传、自动入库、远程统计、冲突合并、双向同步、SMB、SFTP 和服务器助手。Windows 扩展包不能直接运行。

## 首轮构建与验收

第一轮使用[多产品与差异化源码](https://developer.huawei.com/consumer/cn/doc/harmonyos-Guides/ide-customized-multi-targets-and-products-guides/)验证同一客户端。普通包没有协议操作和保险箱别名，选装包包含相关代码。两个构建都没有新增系统权限。此轮按构建选择客户端。

| 环境 | 结果 |
| --- | --- |
| 宿主 | `tests/navidrome.mjs` 验证探测、表单编码、过滤敏感字段、分页、重复项、接口错误、评分、收藏、歌单成员数量与编号 |
| PC 模拟器 API 26 | 打开两首合成曲目。将《四个音符》收藏、设为 5 星并加入「合成歌单」，再次加入被跳过。独立请求确认 2 首、无重复。清除评分、取消收藏后再次读回 0 和未收藏。《潮汐》保持原有 3 星和收藏 |
| API 26 翻页 | 扩至 16 首。搜索 Sequence 得到 14 首。输入新词但暂不提交，翻页仍得到原查询的 13、14 号，返回第一页从 01 开始 |
| PC 模拟器 API 20 | 相同服务、16 首，读取已有歌单、收藏、改为 4 星、重复添加提示、清除评分和取消收藏。独立回读确认修改 |
| 两代模拟器 | 保存成功后关闭应用，重启只显示已保存入口，手动点击才恢复，写开关重置。断开并确认移除后停用，重启仍停用，重新启用不再提供恢复入口 |
| 无测试信任的 API 26 release 选装 HAP | 连接同一临时证书服务失败，未显示连接成功。将选装版按普通包检查，或将注入实验信任的包按交付包检查，均正确拒绝 |

成功的联网实验使用 HDC 回环转发，以及在**独立临时源码副本**内绑定单一回环地址、临时证书与公钥的 debug 包。没有改动模拟器系统信任设置。实验认证材料、服务器、用户数据、原始日志、实验包均不交付。尚需真机与正常受信证书复测。API 26 首包 SHA-256 为 `579e2d22db1ff6f740a057dd881bec9f6598d01de2f9c89dc7099f374badfc3c`，分页修正后的 API 20 和 API 26 实验包为 `58d78d3357a6c50daf5f128f2a0b2c28f0191af087a3ec78425882c335a05213`。无实验信任的首轮选装 release 内嵌 HAP 为 `339d045e0ff1108e2721d4dab5efc4c38a5323863b4d2ef1ce1761004a64ac82`。

[API 26 只读](screenshots/navidrome-26-read.png) · [API 26 歌单](screenshots/navidrome-26-list.png) · [API 20 收藏](screenshots/navidrome-20-favorites.png)
