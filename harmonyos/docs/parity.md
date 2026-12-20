# 三平台对照与迁移契约

2026-12-19 取样。以 Git 标签锁定源码，发版后的验收资料另取自 main。表中鸿蒙列描述 0.1.0 的范围和后续工作，实际通过项见[独立验收记录](../../validation/harmonyos-v0.1.0/README.md)。

| 基线 | 来源 | 核验方式 |
| --- | --- | --- |
| 公共资料 | [0f78ed2](https://github.com/DSHwithdsh/music-workbench-portable/commit/0f78ed2e2d4b28d8c2dbf5015d117a5a056eef81) | 已读 AGENTS、HANDOVER、README、docs/releasing、CHANGELOG-v0.4.1、validation 中两端验收及发布清单 |
| Windows x64 | [v0.4.1+windows](https://github.com/DSHwithdsh/music-workbench-portable/tree/95dc59f41551221fd5b7d5ae0a5c0f763698c027/src) · [扩展](https://github.com/DSHwithdsh/music-workbench-portable/tree/95dc59f41551221fd5b7d5ae0a5c0f763698c027/extensions/navidrome) | 95dc59f，src 比公共基线差 28 个文件。发布清单 8 件，含安装版、便携版、扩展、助手及校验文件 |
| Apple Silicon Mac | [v0.4.1+macos](https://github.com/DSHwithdsh/music-workbench-portable/tree/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3) · [扩展](https://github.com/DSHwithdsh/music-workbench-portable/tree/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/extensions/navidrome) | 964782a，macos-v0.3 比公共基线差 99 个文件。构建 401.1，发布清单 6 件，含 DMG、扩展、助手及校验文件 |

Windows 端源码路径以下相对 `src/`，Mac 端相对 `macos-v0.3/src/`。两者的顶层 Python 文件分别有 38 和 56 个，共有 26 个同名文件，只有 `test_music_catalog.py` 字节一致。Navidrome 1.1.0 各有 12 个 Python 模块，`nd_manage.py` 和 `nd_worker.py` 字节一致。换行符、系统调用和交互也会造成差异，不能从文件数推断业务差距。

| 用户流程和源码入口 | Windows 0.4.1 | macOS 0.4.1 | HarmonyOS PC |
| --- | --- | --- | --- |
| 启动、页面、键鼠 | portable_entry、apple_music_ui、Tk、windows_drop | mac_entry、mac_glass、mac_page_symbols 及 AppKit 列表、按钮、拖放和焦点桥接 | Stage 单主窗口、ArkUI 导航、桌面表格、原生文件选择与键盘操作，保留窗口系统装饰 |
| 搜索发现 | music_catalog 的歌曲、专辑、艺人检索及分享链接解析 | 同名模块，另有 native_discover、mac_link_editor | Apple 公开目录、地区、类别、专辑、艺人、多选、批量分享链接、本地检索和可下载筛选 |
| 下载与任务 | music_core.Pipeline、本地下载器、service_manager、WSL1 及登录 | mac_service、mac_docker_setup、Docker Desktop 和 ARM 下载器 | 本机可用旧任务报告接续成品或[直连 HTTPS 文件目录](../../validation/harmonyos-v0.1.0/direct.md)。[可选服务](amdl-architecture.md)可收取已有 AMDL 成品或指定 HTTPS 来源，支持查重、多输出、暂停、取消、失败重试和批量入库。未接通 Apple 直接下载和登录 |
| 转码与 CUE | freac_engine 的 BoCA、FFmpeg、DSP、profile、parse_cue、split_cue | 同类流水线，mac_runtime 选择随包编码器 | WAV / FLAC / ALAC 无损互转、单文件 CUE、队列与进度、系统 AAC-LC 128/256/320 和 MP3 320 已通过 API 20 与 26 的模拟器测试。[采样率、位深、命名预设](../../validation/harmonyos-v0.1.0/dsp.md)已接入。响度与多源 CUE 待做 |
| 标签、封面与歌词 | music_tags.TagWriter、music_matching、Mutagen、预览、备份及恢复 | 原生标签表格和表单，增加路径检查 | WAV、FLAC、MP3、音频 M4A 的受保护新副本，无图时可补 PNG / JPEG。预览、内嵌歌词、LRC 导出和 TTML 导入已接入。[拖动多首、歌词、封面到标签页](../../validation/harmonyos-v0.1.0/desktop-input.md)可做本地匹配和逐首预览。在线匹配、批量事务另验 |
| 音乐库 | music_library 扫描、专辑分组和多词检索。试听经 FFmpeg 解码后调用 MCI | 相同分组规则，native_library 及独立播放进程 | 系统文件与目录授权、异步扫描、专辑过滤、AVPlayer、按 SHA-256 查重、保留原件的归档副本。外置盘撤权和断开仍需真机验收 |
| 归档与冲突 | music_organizer 模板、侧车文件、独占创建 | 增加 UTF-8 字节上限及跨卷保护 | 复用安全曲名、冲突不覆盖。已按字节摘要检查重复。原库迁移和附属文件联动另验 |
| 扩展与账号 | extension_host 固定 ZIP 摘要、凭据存储、Windows 子进程 | mac_vault、钥匙串、原生授权提示 | 内置可停用模块，当前不加载插件或读取账号，凭据计划接 ASSET |
| Navidrome 连接 | nd_api、nd_engine、nd_manage，OpenSubsonic，FLAC 自动入库、歌单、收藏、评分和统计 | 目标和接口接近，管理模块完全一致 | [独立 HSP](../../validation/harmonyos-v0.1.0/extensions.md)已验证分开安装、停用与移除，应用内安装待真机。按需连接，已实现分库检索、收藏、评分、加入已有歌单和本机安全保存。FLAC 自动入库及远端统计待做 |
| 部署与同步 | nd_service 的 MSI / UAC 服务管理，nd_sync 的文件夹、SMB、SFTP | 用户 LaunchAgent、挂载共享与 SFTP | 暂不接管系统服务。优先已授权目录或已有服务器。同步先预览，默认不删除 |
| 独立助手 1.0.0 | nd_remote 配对、容量、脱敏日志、上传、备份和重启 | 独立助手另发，修复 exFAT 同名保护及特定系统启动 | 后续按用户授予的单项能力调用，主程序不捆绑服务器、助手或脚本 |
| PC 交互与分享 | Tk 界面和系统文件交互 | AppKit 桌面布局、拖放和多选 | 红白 / 红黑 / 跟随系统。跨应用拖放、目录多选与候选确认。[系统分享、碰一碰收发注册和沉浸光感](../../validation/harmonyos-v0.1.0/harmonyos-7.md)按能力启用，实际碰传待真机 |
| 更新与安装 | app_updater、windows_update，平台标签和 EXE / ZIP | app_updater、mac_update，平台标签和 ARM DMG | 未签名调试 HAP 和 release 模式 APP。[手动和可选启动检查](../../validation/harmonyos-v0.1.0/updates.md)只识别 `vX.Y.Z+harmonyos`，可以跳过版本、查看说明。签发和安装另验 |

## 共享规则与待同步事项

- `music_library.py` 的 `quality_badge` 只在无损格式且位深大于 16 或采样率大于 48000 时显示 Hi-Res。`filter_tracks` 将查询词逐个匹配标题、专辑、艺人及专辑艺人，`group_by_album` 按专辑艺人和专辑分组，按碟号、曲号和标题排序。扫描跳过隐藏项、链接和 `tag-backups`。
- `music_organizer.transcode_name` 仅在缺少标题标签时推断并移除编号前缀，保留数字歌名，过滤跨平台非法字符、保留名和隐藏前缀。Windows 现有实现只限 150 个字符。Mac 增加 UTF-8 180 字节上限，为冲突编号和回执留空间。建议 Windows 同步长中文和 emoji 回归，避免在按字节限长的共享卷上失败。此分支不改两端实现。
- `music_core.Settings` 保留 `active_transcode_preset`、`transcode_output`、`dsp_sample_rate`、`dsp_bit_depth`、`dsp_loudness` 等语义。鸿蒙的目录为授权 URI，不能移入旧系统的绝对路径。两端默认 `aac_256`，鸿蒙首版以本机验证过的无损路径优先。文件名规则独立于编码器。
- `music_tags.proposed_changes`、`TagWriter` 和 `test_music_tags.py` 约束自动补空。保留多值、原封面、已手改标签及独立歌词。写入前重新检查源文件，失败不替换，给用户预览差异。转出无法完整承载标签的格式时明确说明。
- `extensions/navidrome/nd_sync.py` 的冲突预览、大批消失熔断（超过 20 个或超过基线 10%）和恢复能力应与协议一起移植。Mac 的 [Windows 复核清单](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/validation/macos-v0.4.1/WINDOWS-FOLLOWUP.md) 保留原有跨端问题。
- 只有分支内的回归数据、接口草案与差异清单可以先演进。共享接口变更须与两端维护者确定共同提交。未代替维护者发送消息、改动他们的文件或重新执行其他平台发布。

[Windows 验收边界](../../validation/windows/v0.4.1-release.json)仍含真实 UAC 和跨机验证。[Mac 验收](../../validation/macos-v0.4.1/release.json)中的设备、SMB 回环和安装结果仅对 Mac 有效。本文依据源码和已有报告，不重复宣称两端真机复验。
