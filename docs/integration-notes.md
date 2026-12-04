# 集成与验收笔记

这些笔记整理自项目早期的 AMDL、fre:ac、MusicTag 使用记录和 v0.2 的实现。下文中的“当前”和待验收项目以 v0.2 为时间点。现行开发与验收入口见 [v0.3.3 维护交接](../HANDOVER.md)。

## 下载与转码

- `apple_music_ui.py` 提供搜索、链接解析、专辑选择与任务界面。`music_core.py` 调用 AMDL 下载器与 fre:ac，并管理产物和校验结果。Windows 的 WSL 服务由 `service_manager.py` 负责，Mac 的 Docker 服务由 `mac_service.py` 负责。两个平台都使用本机的 10020 和 20020 端口。调试时分别确认目录查询、服务状态和输出文件。
- 保留原文件，生成 FLAC 等级 6 归档或 AAC-LC 256 kbps 立体声副本。Windows 使用 FDK，Mac 适配 CoreAudio。在 fre:ac 手工核对时选 AAC-LC。转码中断时用完整音频流解码确认产物，重新编码前将未完成的文件移出输出目录。
- 对无损结果比较解码 PCM。对 AAC 结果检查编码档位、音频时长和解码可用性。遇到封面解码问题时单独验证音频流。检查 ALAC 位深时以实际音频编码配置为准。不同平台 AAC 编码器的输出可以不同。
- 目录地区、账号订阅和实际可下载曲目在目标环境分别验收。替代服务曾考察 apmyx Wrapper Lite。其连接方式与当前 AMDL 流程有差异，启动请求的结果还需通过完整音频文件验证。当前发行包仍以原 AMDL 工作流为准。

## 标签、封面与歌词

- `music_matching.py` 用 Apple 公开音乐目录匹配标签和封面，用 LRCLIB 检索歌词。搜索使用歌曲文字信息。`music_tags.py` 用 Mutagen 读取或写入 M4A、FLAC 和 MP3，并执行写前备份、PCM 校验和失败回滚。
- 早期记录中的 MusicTag 自动匹配需要在界面中确认并保存。歌词还需核对内嵌标签或同目录的 LRC。v0.2 的内置匹配在工作台内完成，外部 MusicTag 入口用于打开指定目录。
- 验收覆盖标签与封面读取、同步 LRC、纯文本歌词、已有值保留、匹配候选确认和写入失败回滚。测试用音频可以由程序生成。

## 发布验收

- Windows 便携包检查完整解压、无外部工具 PATH、中文和空格路径、GUI、转码、标签事务及服务准备计划。新电脑首次启用 WSL1、服务导入、账号登录和下载，需在目标电脑单独测试。
- Windows 安装器曾通过 `/PORTABLE=1` 的安装、重装及卸载保留数据测试。标准安装的开始菜单快捷方式和卸载登记尚待验证。
- Mac 构建时检查 ARM64、应用依赖、GUI、FLAC 与 CoreAudio AAC，随后在目标 Mac 实测 Docker 登录和下载。记录具体系统版本和签名状态。当前进度见 [Mac 构建状态](../macos-v0.2/BUILD-STATUS.json)。

Windows 版第三方二进制来源与各组件许可见 [THIRD-PARTY.md](../THIRD-PARTY.md)。Mac 版固定输入见 [prepare_assets.py](../macos-v0.2/prepare_assets.py)。
