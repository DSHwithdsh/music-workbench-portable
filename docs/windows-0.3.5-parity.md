# Windows 0.3.5 与 Mac 0.3.4 业务差异

基线为 main 的 7587ffb。按函数比较 src 和 macos-v0.3/src，结合两端 0.3.4 验收记录复核。下表记录修改前的状态与处理方向，实测结果见 [Windows 0.3.5 验收记录](windows-0.3.5-validation.md)。

| 模块 | 已共用的行为和区别 | Windows 处理方向 |
| --- | --- | --- |
| music_tags | 两端按 PCM、源文件及歌词签名校验。Windows 编辑会整类删除 COMM/USLT、用单张图替换整组封面，Mac 保护描述帧和附图。两端清空无描述帧时仍可能丢失其他语言。 | 优先保护其他语言、描述帧及非正面封面。新增文件排他提交，恢复前核实备份路径、关联回执和目标。 |
| music_organizer | 模板、预览、附属文件和逆序回滚一致。Mac 对低精度时间戳增加内容摘要，Windows 使用文件 ID 和时间。 | 对齐低精度文件系统检测，保留 Windows 排他重命名、跨卷校验，拒绝链接及目录联接造成的越界。 |
| music_core | 下载准备、停止标记、逐轨校验和临时目录相近。Mac 有进程期限、排他发布和旧版单声道 AAC 限制。Windows 原有硬链接发布、日志脱敏、FFmpeg DLL 环境和 ANSI 兼容路径。 | 避免读管道无限等待，保留安全停止语义，修正旧回执、孤立回执、隐藏文件和准备取消顺序。保留 Windows 工具链。 |
| freac_engine | 预设、DSP、CUE 时间和质量校验一致。Mac 允许 CoreAudio 与 FDK，兼容反斜杠并过滤隐藏候选。 | Windows 原生识别反斜杠。过滤无效候选，保留 FDK 参数和 MP3/Opus 的完整 FFmpeg。 |
| music_library | 分组、音质和筛选相同。Mac 先响应取消，使用 afplay，Windows 过滤 junction 并用 MCI。 | 提前检查取消，保留 MCI 与 FFmpeg。 |
| music_catalog | 目录异常处理、搜索合并及解析相同。只有 artwork_png 调用环境不同。 | 保留 Windows DLL 路径，回归已有测试。 |
| music_matching | 文件内容相同。 | 不重复改写，保留补空和匹配阈值。 |
| music_app | 队列、停止、回调和报告均有错误恢复。Mac 使用原生窗口和独立服务生命周期，Windows 使用 WSL1 登录管道及会话标识。 | 检查工作线程异常、停止和超时的最终状态，保护已有凭据及拒绝访问分支。 |
| app_updater | 旧版都依赖全局 Latest。Mac 校验 DMG，Windows 只看版本号，可能误报或遗漏。 | 按平台标签与本仓库 Windows 附件核对，兼容旧统一发行；离线失败不打开错误链接。 |
| release_notice | 两端都有按版本、系统分节和关闭偏好。Mac 有原生分组及更新按钮，Windows 使用 Tk。 | 保留窗口及偏好，按系统打包，处理分组标题并复测。 |

## 分阶段提取建议（待确认）

1. 先以 music_matching 为无差异样本，抽出纯匹配规则，随后提取 music_catalog 的目录解析和 release_notice 的平台筛选。比对双端固定输入、异常数据和输出，再决定是否迁入 core/。
2. 下一批适合共享的内容是版本与附件筛选、CUE 解析、标签字段选择及回执判断。文件提交、路径比较、进程取消需要分别测试 NTFS、exFAT、APFS 后再抽象。保留本机服务、播放、凭据及 UI 适配层。
3. 如获批准，两端同一提交更新导入、打包清单和测试，在纯源码和冻结包中验证模块来源，继续兼容旧设置与回执。本分支不改目录布局、Mac 代码或双端构建接口。
