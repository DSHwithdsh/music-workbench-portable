# 给 Windows 维护者的 Navidrome 复验说明

两端各自打包一套扩展源码。相同版本也要核对文件和测试。以 0.4.0 为例，工作进程入口 `nd_worker.py` 在两端逐字节相同（Git 对象 `8637f6a`）。试听在 Mac 使用 `afplay`，在 Windows 使用 `winsound`。选取共享目录时，Mac 使用 Finder 已挂载的路径，Windows 还要解析 UNC 和映射盘。这些地方应保留各端的实现。

下面的搜索和扫描逻辑使用相同的服务器接口，可以分别复验和对齐。Windows [0.4.0](https://github.com/DSHwithdsh/music-workbench-portable/tree/b8af10e96116154caad204eae9e91313a370a6b8/extensions/navidrome) 与 [0.4.1](https://github.com/DSHwithdsh/music-workbench-portable/tree/95dc59f41551221fd5b7d5ae0a5c0f763698c027/extensions/navidrome) 这两个文件的 Git 对象相同。下表列出在 Mac 端复现、可由 Windows 维护者独立验证的两项改动。尚未在 Windows 复现。

| 位置 | 两个 Windows 标签的文件对象 | Mac 修复 |
| --- | --- | --- |
| [nd_api.py 第 176 行](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/extensions/navidrome/nd_api.py#L176) | `e6529a381e6b2f8b85b9709a162313a9189259f2` | [完整歌名检索为空](https://github.com/DSHwithdsh/music-workbench-portable/commit/540eacdaa0bf649923baec0fc5803046395c8774) |
| [nd_files.py 第 466 行](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/extensions/navidrome/nd_files.py#L466) | `4369b9d12344d0e5b9bdd4ca11c8b54d3dd014d5` | [首次定向扫描未发现测试曲](https://github.com/DSHwithdsh/music-workbench-portable/commit/a4dabaa9932240dd28bd99943c8997f577b099dd) |

## 复验步骤

1. 在隔离的 Navidrome 0.65.0 曲库中发送一首标题为「Café 乐队」的合成 FLAC 和同名 LRC。分别检索「Café 乐队」「Café」「乐队」，观察同一曲库下的结果和入库状态。[Mac 复现](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/50402807099)中音频摘要相同，完整查询返回空，两个单词都能找到同一首歌。
2. 保留现有完整查询。仅在多词查询返回空时追加一次同库单词查询，按规范化后的完整标题过滤。原有艺人、专辑、时长、大小、音频规格和歧义判断继续有效。候选达到查询上限、跨曲库、不同艺人、现场版或多条匹配时不能误报成功。
3. 模拟首次目录验证时服务器接受了限定目录的扫描，第一次查询却未找到测试曲。只对接受过请求的管理员连接，在 6 秒后复核测试文件身份并补一次同目录扫描。普通账号、拒绝扫描和未知版本均不增加扫描请求。超时不绑定目录，清理自身测试曲，保留已有文件。
4. 对照 [Mac 扩展测试](../../macos-v0.3/evidence/test_navidrome.py)中的 `test_compound_title_missing_in_server_search_keeps_exact_verification` 和 `test_probe_repeats_only_the_accepted_target_when_initial_scan_misses_it`。另测同名文件保护、离线恢复及共享权限拒绝。

只移植上述通用逻辑和测试。Windows 目录访问、共享盘及凭据处理沿用 Windows 代码。若随下一版采纳，使用 Windows 构建流程生成新的 ZIP 和对应的宿主摘要，保留已发布的 0.4.0、0.4.1 附件。
