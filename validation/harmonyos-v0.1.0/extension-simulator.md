# Navidrome 装卸与故障复测

2026-12-20 UTC。DevEco Studio 26.0.0.865、HarmonyOS SDK 26.0.0.105，ARM64 PC / 2in1，独立模拟器。测试数据均为合成数据。开发机的工具、镜像、构建目录和临时服务位于外置测试卷。没有连接真机、登录华为账号、发布 GitHub Release 或修改系统安全策略。

## 三条路径

- **开发分包**使用同一个 APP 中的 `entry-default.hap` 和 `navidrome-default.hsp`。HDC 和[开发工具](../../harmonyos/tools/navidrome_module.py)实际把分包装入、移除，主程序不变。工具仅移除目标模块。
- **应用市场**使用独立包名的调试副本和同批调试 HSP，按照[华为接入调试流程](https://developer.huawei.com/consumer/cn/doc/doccenter-capabilities/store-moduleinstall-arkts/)把文件放进 `cache/moduleinstall/navidrome`。调试副本显示「调试按需安装」按钮。正式逻辑仍只在应用市场安装来源且系统支持时显示市场入口。
- **鸿蒙 7 自分发**通过[插件管理接口](https://developer.huawei.com/consumer/cn/doc/harmonyos-references/js-apis-pluginbundlemanager/)请求安装 `mwbnavlocal.hsp`。安装接口、应用市场和普通分包分别验收。两份 HSP 的包名和用途不同，不能互换。

## 开发分包与主程序

先只安装主程序，核对系统模块列表中没有扩展。主程序运行时追加分包两次，刷新并打开、启用，尝试在用时移除。关窗后只卸载分包，重复执行一次，再次启动工作台、查验下载页。重新安装，检查启用状态、手动连接入口、停用及退出。最后复核同一首合成样例的三个文件的 SHA-256。

| 项目 | HarmonyOS 6.0.0.48 · API 20 | HarmonyOS 7.0.0.107 · API 26 |
| --- | --- | --- |
| 仅主程序 | 未安装，不显示鸿蒙 7 专属入口 | 未安装，显示在线、文件、直链三个入口 |
| 运行中加装、重复加装、刷新、打开 | 通过 | 通过 |
| 运行中移除 | 工具拒绝，主程序保留 | 工具拒绝，主程序保留 |
| 关闭后移除、再次移除 | 仅 entry 保留，复查通过 | 仅 entry 保留，复查通过 |
| 重新安装 | [已启用，未连接](screenshots/extension-reinstall20.png) | [已启用，未连接](screenshots/extension-reinstall26.png) |
| WAV、FLAC、M4A 与本机原样本对比 | 三项哈希不变 | 三项哈希不变 |

**一次启动命令成功不作为验收依据。** 两台各有一次在移除分包后立即调用 `aa start`，系统报告启动成功，随后未见窗口，进程也不在。再次启动后恢复。当时主程序刚覆盖安装，曾在运行中加装分包、启用、关窗并连续两次调用移除工具。系统记录的包移除事件和启动事件时间接近，未定位到明确崩溃原因。

- API 26 另外做了 9 轮对照。主程序关闭时先装分包，4 次卸载后立即启动，2 次间隔 2.5 秒。另 3 次先装分包、打开扩展、正常关窗再卸载并立即启动。9 次都见到进程和可操作的扩展入口。在最后一批 APP 上重复完整的运行中加装和移除流程也通过。
- API 20 另外做了 6 轮运行中加装。3 次移除后立即启动，1 次等待 1.8 秒，另 2 次先覆盖安装 entry 再复现全套操作。6 次均正常。上述反复装卸均在开发模拟器上完成。保留偶发问题记录，尚不能将它归因于某一个操作或判定已修复。

## 应用市场的两种故障

两台模拟器上应用市场均为 `6.3.1.300`。首次启动时，经用户明确同意，分别确认了允许联网和访问该模拟器内的应用安装列表的提示。未登录任何账号。两台首页均显示无法获取内容。以下是调用[按需分发接口](https://developer.huawei.com/consumer/cn/doc/harmonyos-references/store-moduleinstallmanager)的实际结果。

| 条件 | 结果 |
| --- | --- |
| 两台不放调试分包 | 收到 `MODULE_DEBUG_FILES_NOT_EXIST`（-9）。现在能明确提示缺少调试分包 |
| API 20，放入入口模块缓存 | 文件写入、读回及校验通过，市场返回 -9。应用级缓存和入口模块缓存路径不同 |
| API 20，放入应用缓存 | HDC 直接创建目录被拒绝，因此[调试副本](../../harmonyos/tests/extension_probe/MarketCache.ets)使用 `getApplicationContext().cacheDir` 准备自身测试分包。市场读到 240548 字节，返回请求成功、任务状态 1，随后状态 -1。三次系统记录均显示 `appIdentifier is wrong`，该未签名调试应用的标识为空。未装入分包。已验证[针对调试版的核对提示](screenshots/extension-market-sign.png) |
| API 26，HDC 放入应用缓存 | 同一文件大小与 SHA-256 核对通过。用户同意应用市场提示前后、重启模拟器后，系统服务均报告 `not agree base statement`。重启后应用市场界面不再询问。不能把界面已确认推断为后台服务已就绪，也不能从日志断定是哪项声明或系统实现导致 |

两种限制都发生在实际安装前。[华为本地调试要求](https://developer.huawei.com/consumer/cn/doc/doccenter-app-quality/bpta-modules-on-demand-loading/)使用同一调试证书、相同版本的主包和按需包。[自动签名文档](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/ide-signing-auto/)说明了 `appIdentifier` 的来源。工程与外置隔离工具目录没有对应的调试 Profile。下一步应使用开发者生成的一套匹配签名来复测。没有生成虚构标识、改系统配置或借用其他平台的签名，也没有证据说明仅补签就能让 API 26 的服务工作。

[市场适配器](../../harmonyos/entry/src/main/ets/optional/Market.ets)原来遇到无回调时，要到 180 秒总时限才返回。增加首次响应计时。第一次轮询观测到[未响应提示](screenshots/extension-market-warning.png)约在 11.2 秒，[恢复安装操作](screenshots/extension-market-timeout.png)约在 31.0 秒。代码计时分别为 10 秒和 30 秒，轮询和取界面有开销。可再次尝试、手动停止等待、改用其他入口。收到对应任务的有效状态后不再应用 30 秒限制。人工时钟测试另验证到达 40 秒的正常下载、迟到回调、停止等待与实际请求取消的区别。未验证市场真实联网下载。

## 在线、直链和文件三种入口

API 26 的产品包直接请求 GitHub 本项目的 `v0.1.0+harmonyos`，显示该版本尚未发布插件。没有向 GitHub 添加任何发布资产。两台 PC 均通过独立测试包实测了公开校验文本的跳转、读取和摘要核对，共 105 字节。另用 105130 字节真实插件和合成发布记录验证单字节改动会被拦截。

为覆盖尚未对外发布的流程，[独立调试工程与操作说明](../../harmonyos/tests/extension_probe/)使用新的测试包名和回环 HTTPS 服务。只替换插件请求的目的地与测试 CA，模拟发布记录、校验文本、附件与跳转。测试文件为真实构建的 241676 字节调试插件，使用真实的 ArkUI 按钮、传输、核对、暂存和系统安装接口。普通分包的动态加载测试不使用网络转发。

| 实际点击的场景 | 观察 |
| --- | --- |
| 404、429、错平台、重复附件 | 分别显示未发布、限流、无匹配版本、附件不完整。均停在发布记录 |
| 校验文件内容错误 | 校验文件与发布记录相符，但和主包固化摘要不符，没有再请求插件 |
| [改动一个字节](screenshots/extension-https-damaged.png)、少一个字节、多一个字节 | 拒绝，未交给系统安装 |
| 跳转到非附件域、第二次跳转、传输中断 | 未请求非允许目标，未跟随第二次跳转。恢复服务后可以重新请求 |
| 模拟正常发布，直接响应或单次跳转 | 两种均通过附件核对，最终收到真实系统错误 17700101 |
| 手填单文件链接 | 延迟可取消，损坏、截断、跳转被拒绝。正常内容通过核对后收到 17700101 |
| 工作台从文件选择配套的发布模式插件 | 经系统文件选择器交给安装器，返回 17700101。没有显示「打开扩展」 |

系统错误 17700101 属于[通用包管理服务错误](https://developer.huawei.com/consumer/cn/doc/harmonyos-references/errorcode-bundle/)。此镜像在 `CheckExternalSourcePluginSwitch` 处报告 `SECURITY_PRIVACY_SERVER_ENABLE is disabled`。通过应用权限检查不等于具备完整的系统服务。另用[开发命令](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/bm-tool/) `bm install-plugin` 测同一开发包的独立插件，结果为 9568433，宿主权限检查失败。[自分发权限](https://developer.huawei.com/consumer/cn/doc/doccenter-capabilities/restricted-permissions/)与常规插件的权限不同。这两条路径的错误不可互相替代。没有看到自分发插件安装成功，不能确认其加载、卸载和重装。

### 取消、重试与暂存文件

调试服务将响应推迟 9 秒。原来在下载插件正文时点取消，经过约 7.69 秒才在界面看到结果。现在将发布信息、取件及 CDN 响应放在同一可取消的 RCP 会话中。禁用自动跳转，仍只接受校验后的单次附件跳转。手填地址优先使用同一类会话，仍拒绝跳转。

最终一轮在获取发布信息、核对校验文件和下载正文时分别点取消，约 0.77、0.80 和 0.78 秒后读到「下载已取消」。手填直链约 0.78 秒。以上均为输入命令完成到 UI 树观测到结果的时间，不代表网络传输何时停止。取消后立即重试正常，切走页面再回来仍可重新操作。失败后检查应用及 entry 模块缓存，没有遗留 `mwb-plugin-*.hsp`，未留下安装成功记录，系统插件清单为空。应用市场的独立调试缓存另计。

最终实验 HAP 为 `50816620ecbec6557a4e2f350986c96ac3d28eb39688cc78231e3382cb35c4aa`。另用 API 20 调试副本 `8e5261fa6f81ed94f824ac7091dcc5ba3d62ab75a4c7d34f785500f8985f3972` 复核了安装任务失效的提示。两者都不交付。产品包检查会拒绝测试包标识、测试地址或内置的调试分包。已清理测试私钥、端口转发和独立调试应用。

## 卸掉扩展后的主程序

确认系统只剩 entry，`hdc fport ls` 为空，再使用[项目公开样例](http-source/README.md)。只通过工作台直接访问 GitHub 原始文件服务。选择原文件、FLAC、AAC-LC 256k，按艺人和专辑输出，转码只补空白标签。点「加入音乐库」后读回全部成品。没有启动配对服务、Wrapper 或 Navidrome。

用 [check_sample.py](../../harmonyos/tests/check_sample.py) 与 FFmpeg、FFprobe 8.1.4 核验。原件 352844 字节，与源 WAV 逐字节相同。FLAC 31281 字节。两者均为 44.1 kHz 双声道，解码后 88200 帧，PCM SHA-256 均为 `3f88b39d496df4ccef226e229b985892ce0ba40bbbb07d7c475c997f5e37f835`。AAC-LC 的 M4A 文件 21716 字节，容器时长 2.000 秒，直接解码 89088 帧，包含[尾部填充](aac-playback.md)。两种转码副本的标题、艺人、专辑核对通过。此次验证仅代表授权合成样例直连下载，未尝试从 Apple 获取完整曲目。

API 26 已验证[完成 1 / 1](screenshots/extension-post-download26.png)和[三份成品入库](screenshots/extension-library26.png)。API 20 也[完成下载和入库](screenshots/extension-library20.png)。两台均用最终 APP 内的 HAP。每台的三个新文件与本机此前保留的输出逐一比对，内容相同。两个系统的 AAC 编码结果不同，分别与各自的[历史样本](direct.md)一致。

## 编译和回归

执行 `bash tools/build.sh --offline` 以及 `MWB_BUILD_MODE=app bash tools/build.sh --offline`，调试和发布模式均编译通过，产物未签名。以下为最后一批未签名开发包。不要将同一版本不同构建的 HAP 和系统分包混用。

| 文件 | SHA-256 |
| --- | --- |
| release APP | `d263e09c1701dd44d1060940b11fa934fa7c9b2445d588ef966daae2198fc23e` |
| APP 内 entry-default.hap | `cac2cda3ab6380c685fd7c1cb8113a822e530ddb6028c74a7869b1eb90a78afa` |
| APP 内 navidrome-default.hsp | `9273edb2c90a7148fad72690102129586631d8d673fa12503bb6f1d244fa8092` |
| release 自分发 mwbnavlocal.hsp | `73acbcb8050da0fb6a161fd9128a3a254463d9c68a6d715aefb9bfc5fc354f91` |
| debug entry-default.hap | `b2a8c073b2e03e3623084d900aee17f2b2fe7e24b1984c28af3cb5e0867a4c31` |

另在独立源码副本执行 `MWB_LONG_TEST=1 MWB_TEST_SERVICE=1 bash tools/test.sh --offline`，同时指定参考仓库、SDK、媒体依赖缓存和 FFmpeg。通过市场回调、附件校验、分包工具、两端 0.4.1 规则、Go 服务、AAC 时间线、59 项音频转换及标签与存储回归。宿主 600 秒 24 位立体声 WAV（345600044 字节）转 FLAC 再还原，PCM 相同。编译器保留未配置签名、HAR 依赖、部分系统能力等警告。没有验证真机、正式上架、市场线上交付或实际个人账号。
