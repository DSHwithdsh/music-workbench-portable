# openEuler 与鸿蒙 PC 的同机文件交付实验

**2026-12-19 UTC · 独立虚拟机和模拟器已验证，华为融合开发引擎真机待测。** 目的为检查同一台物理电脑上，独立的 Linux 进程与原生鸿蒙界面能否配对、分段接收、核对及处理自有音频。开发机这一次承担了转发。所有音频均为合成数据。产品包没有新增联网权限或依赖。

[真机复测及构建说明](../../harmonyos/tests/companion/README.md) · [两版原始 Python 规则](reuse.md) · [AMDL 能力与授权边界](../../harmonyos/docs/amdl-local.md) · [上一轮单向回环小样本](loopback.md)

## 运行位置

| 部分 | 本次实际执行 | 在目标鸿蒙 PC 上还需确认 |
| --- | --- | --- |
| 鸿蒙端 | HarmonyOS 7.0.0.107 API 26 官方 2in1 模拟器，ArkUI、Network Kit、系统目录选择器、Core File Kit 和 Node-API | 有效调试签名、真实文件提供方、普通应用访问回环、USB 热插拔与系统休眠 |
| 转发 | [HDC](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-Guides/hdc/) 的反向转发至开发机回环，再用 [Virtualization 的 virtio socket](https://developer.apple.com/documentation/virtualization/vzvirtiosocketdevice) 透传到独立虚拟机回环。TLS 在 HAP 和 Linux 服务之间建立 | 完全移除 HDC 和开发机转接，只用[华为引擎的 localhost 转发](https://consumer.huawei.com/cn/support/content/zh-cn16114638/)验证 TCP 17890。官方网页举例是浏览器，尚未验证第三方签名 HAP 及只监听客体回环的服务是否可达 |
| Linux 端 | 与[原始规则测试](reuse.md)相同的 openEuler 24.03 LTS-SP3 ARM64、内核 6.6.0-132.0.0.111.oe2403sp3.aarch64。独立虚拟机不挂载用户盘，不配置外部网卡。静态 Go 服务直接运行，未启用 Docker | [华为提供的 openEuler 环境](https://consumer.huawei.com/cn/support/content/zh-cn16091898/)版本、用户权限、服务启停、冻结、重启和时间同步仍需复测 |
| 成品 | 仅在鸿蒙端选择带中文、空格与 # 的目录。Linux 端按范围生成字节，无共享音乐库路径，无音频落盘 | 真实外置介质的文件系统支持、可用空间与行为差异。应用端持有权限，Linux 端无需 USB 直通 |

本次没有使用账号、登录凭据、第三方下载器、私人音乐或媒体服务。未测 AMDL 登录、订阅、解密或联网下载。合成样本经过完整的交付过程，不能证明第三方内容允许导出或现有 AMDL 可直接运行。

## 编译和单元测试

- 独立实验 HAP 使用 DevEco Studio 26.0.0.865、HarmonyOS SDK 26.0.0.105。`assembleHap` 执行 34 项任务，Hvigor 用时 4.821 秒。无签名配置。包名 `io.github.dshwithdsh.mwbcompanionlab`，`debug=true`，最低与目标均为 API 26，`2in1`、`arm64-v8a`，清单只请求 `ohos.permission.INTERNET`。使用 [Network Kit HTTP API](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-references/js-apis-http/)。
- 实验包共 1,452,178 字节，SHA-256 为 `c8a03ca4e99e48abc5a989cb7d353c04716d067a376cd2276a12f392b8b471db`。桌面输入测试暴露了配对按钮未随输入更新的问题。改用 ComponentV2 参数组件和密码式数字输入框，确认错误指纹和正确配对两条路径。以下截图均取自修复后的构建或单独注明的主应用。
- Go 1.27.5，Linux ARM64 静态二进制 9,941,804 字节，SHA-256 为 `818bbb0f7deb75dd7bf791e291a75b268fb284a6ef20c8e1ee6bdf92d7ee49f3`。同一源码重新交叉编译，与放入虚拟机的程序逐字节一致。macOS ARM64 和 openEuler ARM64 分别运行 [7 项服务端测试](../../harmonyos/tests/companion/server/api_test.go)通过，包括临时证书、配对码过期及次数限制、重复提交、区间限制、提前确认拒绝与重复回执。macOS 额外通过 `go vet` 和 `go test -race -count=5`。未将交叉编译结果计作运行通过。
- [35 个正式版 Python 函数](reuse.md)在独立进程中另行运行。当前传输协议的测试服务仅处理合成 WAV，没有包含 Python 或第三方下载任务。

## 交付和故障复测

| 操作与证据 | 观察 |
| --- | --- |
| [错误公钥摘要](screenshots/companion-identity.png) | 使用当前公开 CA 与另一轮服务的公钥摘要，客户端拒绝连接，保持未配对。改用本轮公开 JSON，核对终端指纹及短时码后配对成功 |
| [40 秒](screenshots/companion-short.png) | 本地成品回读校验通过，服务确认，无残留暂存文件 |
| [180 秒暂停](screenshots/companion-pause.png) | 服务与 HAP 暂停在 6,291,456 字节，保留暂存 |
| [同名目录替换](screenshots/companion-folder.png) | 暂时移开原目录并新建同名空目录，客户端拒绝继续。替代目录仍为空，移除并恢复原目录。仅模拟路径替换 |
| [中断转发](screenshots/companion-offline.png) | 暂停时撤销 HDC 转发，点击继续后连接失败，仍为 6,291,456 字节 |
| [恢复](screenshots/companion-resume.png) | 恢复转发后观察到 11,010,048 字节，随后 31,752,044 字节。客户端两轮回读通过，服务确认。取回两份成品，校验全部采样及摘要 |
| [损坏检测](screenshots/companion-corrupt.png) | 新任务暂停在 6,815,744 字节。改写暂存文件偏移 800 处的两个字节并保持长度不变。继续后在回读时拒绝交付，无成品。取消后暂存已清理 |
| [同名成品保护](screenshots/companion-conflict.png) | 新任务暂停在 6,553,600 字节。放入同名的测试标记文件。继续后独占创建失败，标记内容在取消前后均不变。暂存已清理 |

暂停和恢复仅在同一前台会话内验证。未测关机恢复、应用被强杀、容量耗尽或并发目录攻击。真实 USB 拔盘可能使文件描述符失效，仍需单独验证。截图只保留应用窗口，显示的是公开文件摘要的前 20 位和随机合成任务编号。配对码、令牌、私钥、终端和个人路径均未纳入。

## 不依赖 Linux 的后续转码

停掉 Linux 和转发，卸载实验包，重新核对并安装[主应用候选包](candidate.md) `3949478a…ad0a3`。使用系统选择器选中接收目录，选“仅本次使用”，保留原默认音乐库。只勾选本次新增的两首 WAV，以原采样率、原位深、压缩等级 5 [导入转码页](screenshots/companion-import.png)。[两项任务完成](screenshots/companion-flac.png)后，取回成品，用 FFmpeg 8.1.4 独立解码为 s16le。逐字节比较结果如下。

| 时长 | WAV 字节 | FLAC 字节 | 双声道帧数 | 44.1 kHz、16 位 PCM |
| --- | ---: | ---: | ---: | --- |
| 40 秒 | 7,056,044 | 648,421 | 1,764,000 | 完全一致 |
| 180 秒 | 31,752,044 | 2,918,024 | 7,938,000 | 完全一致 |

使用 [verify_wav.py](../../harmonyos/tests/companion/verify_wav.py) 独立检查 WAV 文件头、每个声道的三角波和完整文件。此轮 SHA-256 如下。FLAC 摘要只标识这次导出，跨编码器等价性按 PCM 判断。

| 时长 | 目标 | SHA-256 |
| --- | --- | --- |
| 40 秒 | WAV | `181cbd13fd9b81a812549fd49105952664c51432681294fda18a1590c6fdaed1` |
| 40 秒 | FLAC | `d9aa0aa92c40bd26f338bf8c0b34dba889bb6bd6f9b1824da0900aed7d8d6110` |
| 40 秒 | PCM | `c8863dc7724d47c72d0c398d4b47bd7645536872b35b1db5efd7b7849f55e9aa` |
| 180 秒 | WAV | `a455807ccf8c5cac5ab6a45b218b38bdd2b15c39406afaa460945635c69d4c24` |
| 180 秒 | FLAC | `f36bdc3ccd100b6a76de33c42ced5d1c58209b0088324f80979ff05c0aa3772d` |
| 180 秒 | PCM | `ac48ecc441ab9c788f83f89e0ea8d2a254bee407305a4d217062464ebe027d4c` |

复测完成后恢复模拟器原测试输出目录，撤销转发并核对为空，清理本轮生成的公开连接文件、已核对的合成音频和临时会话记录。保留代码、构建步骤和脱敏验收证据。
