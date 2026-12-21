# Windows 0.4.3 智能歌单开发交接

[Windows 0.4.3 发布页](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.3%2Bwindows) · [操作说明](../使用说明.md#navidrome-智能歌单) · [开发期验证](../validation/windows/v0.4.3-local.json) · [构建指南](../packaging/windows/README.md)

在 Windows 0.4.2 的基础上开发。智能歌单随可选的 Navidrome 1.2.0 ZIP 交付。主程序不附带服务端、识别模型或 API 密钥。旧版组件升级后需重新启用。管理员和普通用户均可连接现有曲库，歌单操作受各自的服务器权限限制。只做歌单可以留空目标目录。

## 一次请求经过哪里

1. [桌面入口](../src/smart_playlist_ui.py)在「曲库管理与同步」中显示歌曲、选歌偏好、授权内容、预计调用上限和预览。连接不会自动请求模型，切换服务或地址需重新输入密钥。
2. [组件工作进程](../extensions/navidrome/nd_worker.py)为排队的命令分别保留取消状态。操作按连接交给 [nd_mix](../extensions/navidrome/nd_mix.py)。服务器扫描与评分在本机完成。支持按流派、语言、情绪、场景等特征筛选、限制同一艺人的数量和选取最多三首参考曲。已有标签即可参与匹配。
3. [nd_ai](../extensions/navidrome/nd_ai.py)处理 HTTPS 请求。测试连接仅发送固定示例。理解描述只接收选歌要求，提取筛选规则。曲风识别只使用用户确认的曲目资料。每批最多 30 首，每个连接默认每日 30 次请求，失败也计入本地次数。取消会停止后续调用，已发出的请求可能产生费用。
4. [DeepSeek](https://api-docs.deepseek.com/zh-cn/) 默认选用 `deepseek-flash`，另提供 `deepseek-v4-pro`。[Search](https://api-docs.deepseek.com/zh-cn/guides/search/) 仅在用户开启联网识别后使用，按歌名和艺人获取摘要，再交给模型判断。只接受实际返回结果中的出处编号。单首最多两次调用，搜索按[官方定价](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)单独计费。
5. [MiniMax 国内站](https://platform.minimax.cn/docs/api-reference/text-openai-api)与[国际站](https://platform.minimax.io/docs/api-reference/text-openai-api)分别预置 M4 与 M4 Highspeed。另提供 Gemini、Chat Completions 及 Responses 兼容方式。联网模式仅适用于 DeepSeek 和实现了搜索及引用的 Responses 接口。只发送文字资料，未做波形识别，用户可核查或剔除误判项。
6. 密钥与曲目特征按连接加密。重新扫描时清理超过 90 天的缓存。不能跨连接复用授权和预览。移除密钥与清除特征分开操作。保存时复核歌曲及名称，确认后在 Navidrome 创建普通歌单并核对曲目顺序。疑似写入但无法确认时先刷新服务器列表，避免重复创建。

## 在隔离目录复测

准备全新便携构建和独立组件，使用已验证的 Navidrome 0.65.0 测试程序及配套 FFmpeg。在 Windows 仓库根目录运行下列命令。输出目录需尚不存在。测试不需要付费密钥。

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python validation/windows/test_smart_playlist.py
$fixture = @('--server', '.\fixtures\Navidrome.exe', '--app', 'build/v0.4.3-portable/MusicWorkbench',
  '--package', 'build/v0.4.3-extensions/mw-ext-navidrome-1.2.0-windows-x64.zip')
python validation/windows/check_smart_playlist.py @fixture --output build/smart-check
python validation/windows/extension_desktop.py @fixture --output build/smart-desktop
```

首次测试覆盖 DeepSeek 请求、联网出处、MiniMax 等响应解析、数据最小化、撤销、错误、连接隔离和重复提交。第二步在临时回环 Navidrome 创建七首合成曲，使用源码组件拦截 AI 请求，用打包程序验证连接、缓存重启和实际歌单读写。最后一步验证桌面操作和退出清理。不要把真实曲库、密钥或测试目录提交到仓库。

## 本轮边界

- Windows 本地构建验证使用安装器的 `/PORTABLE=1` 和独立便携 ZIP。0.4.2 和 1.1.0 旧组件升级后，连接、加密凭据文件、暂停队列、自动入库目标及合成音频均保留。未进行标准注册安装、卸载或 WSL 实例测试。
- 真实本地服务器联调通过。AI 网络层使用模拟响应，尚未使用付费账号评测识别质量或在 Mac mini 跨机联调。
- 此测试机的 FFmpeg 写入默认临时目录时，首次绑定同步目录的合成音频探针收到权限拒绝。独立临时目录下本地和回环 SFTP 全部通过。保持默认临时目录、留空同步目标时，智能歌单也通过。未修改系统权限。
