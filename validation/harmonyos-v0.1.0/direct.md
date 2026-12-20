# 原生 HAP 直连 HTTPS 下载

2026-12-20 新增[3 分 12 秒整曲复测](full-track.md)和[整曲清单](https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/3859ba67e141c691a24a939607727261cb4199fc/validation/harmonyos-v0.1.0/http-source/full.json)。下面保留最初的两秒样例和手动指定目录的方法。

2026-12-19 UTC。用相同的未签名 release HAP 在两台官方 PC 模拟器上从项目公开仓库实测。此路径**不启动工作台服务、Linux 或 Wrapper**。仅访问自制的两秒合成音阶。Apple 的公开目录查询和从 Apple 服务器取得完整曲目是另两项能力。

## 直接粘贴一条链接

2026-12-20 UTC，使用[分包版主程序](extensions.md)从普通系统网络重测。先单装主程序，在「下载与任务 → 音乐下载 → 导入已有下载」点「通过清单链接」。粘贴[清单链接](screenshots/link26-address.png)，令牌留空，点「读取并核对」。

```text
https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/6a5fb383fb8cffa13e279bc4df0cdb1b8812196c/validation/harmonyos-v0.1.0/http-source/sample.json
```

两台模拟器在无 HDC 端口转发、使用系统信任时均收到「HTTPS · 1 首」。全选后选择原文件、FLAC 和 AAC-LC，打开补空，指定新的输出目录。先确认[完成 1 / 1](screenshots/link26-finish.png)，再确认[三份成品入库](screenshots/link20-play.png)。按下方同一脚本取回核验。

两边的原件、FLAC 和解码 PCM 摘要均与下方首轮记录相同。新版的 AAC-LC 时间线为 88200 帧，2 秒。直接解码为 89088 帧，尾部仍有 888 帧填充，见[AAC 时间线](aac-playback.md)。两台回读的 AAC 均为 21716 字节，标题、艺人、专辑正确。API 20 文件 SHA-256 为 `732409b40ec64323cfe6693aacd4010c9f97dc107ce6626b5145ea7a0baa6f9a`，API 26 为 `1dc95b24c104d0d74504326c57f299c512e5f059faed995850c0a5537a15aed6`。

API 20 另行重装同一主程序，走下方「本机清单加目录」流程，三种成品均再次入库，文件摘要与同日链接测试一致。

## 已有清单文件时手动指定目录

1. 把[远程清单 sample.json](https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/6a5fb383fb8cffa13e279bc4df0cdb1b8812196c/validation/harmonyos-v0.1.0/http-source/sample.json)保存到电脑。在「下载与任务 → 音乐下载 → 导入已有下载」点「选择任务报告或清单」打开它。[目录里的 WAV](http-source/)无需提前下载。
2. 在出现的输入框粘贴下面的目录地址。样例公开可读，令牌留空。点「核对可下载歌曲」。
3. [勾选四个音符](screenshots/public20-songs.png)，选择[原文件、FLAC 和 AAC-LC 256k](screenshots/public26-review.png)，开启补全空白标签。指定空的输出文件夹，点「开始下载」。[完成后](screenshots/public26-finish.png)点「加入音乐库」，应出现[三个可试听的文件](screenshots/public26-play.png)。

```text
https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/6a5fb383fb8cffa13e279bc4df0cdb1b8812196c/validation/harmonyos-v0.1.0/http-source/
```

服务器须提供系统信任的 HTTPS 证书、单段 GET 和正确的文件长度。使用本机清单时目录由用户手动指定，使用链接时固定在同一 HTTPS 目录下。清单内容不能指定服务器。正式使用时请换成自己的文件源和匹配的清单。[接口与限制](../../harmonyos/docs/task-api.md)包含对象名、状态码和重试规则。若当前网络无法连接 GitHub 原始文件服务器，可将同一测试文件放到自己能访问的 HTTPS 目录中再测。

## 首轮公网对照（本机清单加目录）

- DevEco Studio 26.0.0.865，SDK 26.0.0.105，目标 26、兼容 20、arm64-v8a。APP SHA-256 `866bb949f28d57678dbe7462ca23048250958ba1d85f59becf100c24bad04aaf`，从 APP 取出的 HAP `94365fcc22f43be630902d5f175684d1f97c3e53a23ace66b8b6291fb8ba2e9f`。API 20 用 RCP，API 26 用 Network Kit。安装、操作和取证使用 HDC。两次公网下载前均检查无端口转发，使用系统信任，测试根证书未写入这些包。
- 以独立 HTTPS 请求核对 `0-0`、`0-262143`、`262144-352843`，均为 HTTP 206。两个正文片段拼接后与原始 WAV 逐字节一致。对象名含中文、空格、井号、与号和百分号。
- 两台设备各取回一次整个下载目录。用 [check_sample.py](../../harmonyos/tests/check_sample.py) 和 FFmpeg 8.1.4 检查。目录均为 `合成测试/传输样例/`，只有预期三个成品。WAV 按字节保留，无标签的原件在曲库里显示「未知艺人」。两种转码副本标题、艺人、专辑已补全。
- 原文件 352844 字节，SHA-256 `3b950c9e9441984aa5f99d0fcf449023d0deac1f1cd7af58658488a41328daac`。FLAC 31281 字节，SHA-256 `6bf36f4f2032e56f3f7a782f7b86524f9c25eabc9ed2c16e27947a6fe13dc60a`。两系统的 WAV 和 FLAC 各自独立解码，均为 44100 Hz、双声道、16 位、88200 帧，PCM SHA-256 `3f88b39d496df4ccef226e229b985892ce0ba40bbbb07d7c475c997f5e37f835`。

| 系统 | AAC-LC in M4A | SHA-256 |
| --- | --- | --- |
| 6.0.0.48 API 20 | 21708 字节，2.043356 s，90112 帧 | `1a9937fc3a3bcafd9c9cb7946b6f9ca35ffcd8f2bdb11c4fe1626d8d33133279` |
| 7.0.0.107 API 26 | 21708 字节，2.043356 s，90112 帧 | `4dcefcb15a112d56a368800848fb244f01175e6774f789fe8028902f6ded3364` |

这些 AAC 数字是[修正播放时间](aac-playback.md)前的实测值。AAC 是有损编码，实际码率和输出字节依编码器而异。

## 错误处理与回归

- API 26 使用普通 debug 包访问本机自签名测试源，[证书校验失败](screenshots/direct26-badca.png)，未列出歌曲。另用**仅限回环测试的临时调试包**，只向测试地址提供临时证书和公钥校验值。没有在设备安装信任根，临时包不随开发包提供。
- 上述临时包直连[合成源](../../harmonyos/tests/https_origin.go) `--anonymous-loopback`。服务返回 403、404 的项目各一项不列出。对第一首在偏移 524288 处中断一次，测试端记录从 0 开始共一次、从中断位置恢复一次。暂停后继续成功。内容不符的第二首被拦截，第三首按计划完成。取回两首与[服务转接测试](https-downloads.md)一致。
- 宿主还测试拒绝带账号、跳转、错误编码、返回整文件、截断、长度有误和重复对象，以及读取从两端任务报告生成的远程清单。参见 [origin.mjs](../../harmonyos/tests/origin.mjs)。
- 未宣称在实体华为 PC 运行、未测公网私有服务凭据、未测真实扬声器或设备休眠。大清单核对会产生逐首请求，支持取消。中断恢复限当前连接。

同一公网测试 HAP 的独立回归还包括以下两项。

- API 26 重新启动后选择 Windows 0.4.1 合成报告，API 20 选择 macOS 0.4.1 合成报告。每台核对 2 首、跳过 1 项。两台均选择专辑得到 2 首，原件 SHA-256 与[报告样例](amdl-reports.md)一致。均可一键加入音乐库。
- 两台分别与独立 openEuler 服务配对。仅此回归使用 HDC 回环端口转发。服务在每台测试中均记录一次从头取正文、一次 503 和一次从 524288 恢复。暂停、继续、错误内容未发布、取消失败项、断开通过。每台取回 2 个文件，大小和摘要见[中断测试](https-downloads.md)。大部分 UI 步骤使用外部测试脚本驱动，原有输出目录已记住时使用「更换目录」。
