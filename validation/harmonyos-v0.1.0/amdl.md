# AMDL 与 Apple 曲库 · 主应用验收

2026-12-20 补测见[整曲下载与播放](full-track.md)。可复现的公开样例是自行合成的《落日回旋》。Apple 公开目录可以查到《Nocturne》，当前来源没有这首歌的文件。

2026-12-19 UTC · HarmonyOS PC 0.1.0 开发分支 · Windows 0.4.1 优先，macOS 0.4.1 用于核查上游实现。

**目前能在主应用中检索 Apple 公开曲库，查看服务实际提供的歌曲，再批量下载、转码和加入音乐库。** 完整音频可来自本地成品、用户指定的 HTTPS 目录或工作台服务。下表最早一轮联网只查公开目录，后续增加了[无需独立服务的公网直连复测](direct.md)。传输和音频处理全部使用合成数据。尚未接入 Apple 账户或 Apple 整曲来源，未运行 Wrapper。不能凭目录命中或本次测试判定能从 Apple 下载任意歌曲。

[HTTPS 文件可用性与中断恢复](https-downloads.md) · [离线导入与批量入库](archive-local.md) · [双系统复测与工作台成品接续](amdl-reports.md) · [引导](screenshots/amdl-guide.png) · [专辑选歌](screenshots/amdl-album.png) · [多种输出](screenshots/amdl-output.png) · [队列](screenshots/amdl-queue.png) · [加入音乐库](screenshots/amdl-play.png) · [音频检验数据](amdl-media.json)

## 环境与边界

- macOS ARM64，DevEco Studio 26.0.0.865，HarmonyOS SDK 26.0.0.105。主应用 `io.github.dshwithdsh.musicworkbench`，`2in1`、`arm64-v8a`，最低 API 20、目标 API 26。原有 `FILE_ACCESS_PERSIST`、`PREPARE_APP_TERMINATE` 加上 `INTERNET`。未签名调试 HAP 通过包结构、依赖和权限检查。
- 官方 PC 镜像 6.0.0.48 API 20 和 7.0.0.107 API 26。下载服务用 Go 1.27.5 构建。独立 ARM64 openEuler 24.03 LTS SP3 在开发机虚拟化环境中实际执行，内核 `6.6.0-132.0.0.111.oe2403sp3.aarch64`。测试副本、媒体、构建缓存和虚拟磁盘位于外置测试卷。
- 联合路径为原生主应用 → 模拟器回环 → HDC 反向转发 → 宿主回环 → 虚拟套接字 → openEuler 中的 HTTPS 服务。开发转接不终止 TLS。核对公开文件指纹后配对，连接资料、配对码、会话和系统日志不入库。
- [早期独立探针](companion.md)仅验证另一套实验协议。本轮在主 HAP 的「搜索与发现」「下载与任务」「音乐库」中操作。
- **未做真机验收**。需要在实际华为 PC 的融合开发引擎中复测共享目录和无 HDC 转发的回环访问，另测安装、真实声卡、挂起、外置盘拔插、同名换盘、安全退出、锁屏长任务、性能、签名及分发流程。没有改动其他平台或发布标签。

## 检索和下载

| 项目 | 实测 |
| --- | --- |
| 引导 | API 26 首次打开五步指南，逐步阅读、指定步骤跳转、跳过、重开及重启后不再自动弹出。API 20 首次打开、下一步和跳过通过 |
| Apple 查询 | 两个系统在美国地区检索 Beethoven，本次各返回 99 项。API 26 从检索结果打开含 12 首的专辑，返回后保留原选择。结果和数量会随目录变化，不保留商用封面或目录内容 |
| 筛选与无结果 | 配对的服务仅有合成曲目。两台均可从 99 项切换「只看可下载」，显示「未找到可下载的歌曲」。返回全部结果后勾选一项，再查所选，只有本次选中的链接进入查询。服务不可达时另报连接失败 |
| 合成编号 | API 26 通过下载服务查单曲 `?i=`、整张专辑、艺人、歌单，分别返回 1、3、6、2 首。不存在的编号返回空。接口另测多链接、未知编号、地区、分页、部分匹配和 Windows 清单格式 |
| 原文件 | API 20 选全部 6 首，收到 WAV、FLAC、ALAC、AAC 共 39,242,790 字节。[6/6 完成](screenshots/amdl-queue20.png)。全部取回，用字节比较及 SHA-256 复核一致。中文、空格、`#`、`&`、`%` 均保留。API 26 另测原文件与转换同时输出 |
| 多格式 | API 26 一张专辑 3 首，各保存 FLAC 和 AAC-LC 256k，共 6 个成品。API 20 一首 WAV 同时生成两种格式。两台加入音乐库均看到 2 个成品，试听进度从 0:00 前进到 0:01。未测扬声器实际听感 |
| 音频和标签 | FFmpeg 8.1.4 解码后所有上述 FLAC 的 PCM 摘要与各自来源一致。30 秒 WAV 的 16 位双声道 PCM 摘要为 `9b3052e314bdb1b2fee6400a8aafdac02570bdeb7f4d14048749c222c0703474`。AAC 时长约 30.023 秒。96 kHz、24 位 FLAC 输出保持原规格，AAC 为 44.1 kHz。读回「晨光」的标题、艺人、专辑、曲号和碟号，「潮汐」两种输出均保留双艺人和 1,807 字节的封面 |
| 断线 | API 20 在 [10.3 MiB 处暂停](screenshots/amdl-pause20.png)，暂时撤掉开发转发，点继续后[失败项仍保留原进度](screenshots/amdl-retry20.png)。恢复转发后点「重试失败项」。API 26 另在 19,398,656 字节处中断重试。两次取回的 180 秒 WAV 都与 31,752,044 字节的来源一致 |
| 暂停和取消 | API 26 暂停时两次检查暂存文件均为 23,855,104 字节，间隔 1.25 秒。继续后逐字节一致。两代另测中途取消，专用空输出目录无新增文件 |
| 查重和退出 | API 20 更新安装后重复选择同一首 WAV 的双输出，两份结果检验后跳过。窗口连接中关闭，进程退出。API 26 同批 1 首已存在、2 首新增，保留已存在文件。最小化及恢复后仍能看到曲库和下载队列，断开后窗口正常退出 |

### API 20 暂存问题及修复

旧调试包 `f7b5009` 在 API 20 的系统文档目录创建了 6 个暂存文件。虽然成品比对无误，系统拒绝清理全部 6 个 `.part`，任务显示了残留提示。修复后，API 20 至 25 使用应用私有的匿名文件，逐首先检查临时空间，再写入缓冲。用户所选输出目录在分段处理时继续复核。临时文件随描述符关闭释放。只有 API 20 验证了此兼容分支，21 至 25 未实测。API 26 使用所选目录暂存，转码还需应用缓存。设备和文件提供方的行为可能不同。强制退出或断电时仍应检查最近输出。

## 构建与复现

各次调试构建分开记录。下列结果覆盖开发过程，不代表所有场景在同一个文件上重复执行。

| HAP SHA-256 | 设备及验证范围 |
| --- | --- |
| `c090c71a0ffb2ba661fb808d42670b51e6867c4beb3833b4a00be2b908eedf54` | API 26 引导、重开和启动恢复 |
| `89d55b2570bafc781b38439119694e51268b5c51bb91ee769c10a4c7eec339a4` | API 26 在线查询、打开专辑与返回 |
| `79424d38f736b2aa64126fe0e1842df178432df376221a0f3fefe5a795fbefca` | API 26 分类链接、原文件、多格式、取消、重试和查重 |
| `f7b50090456807f25119820e06b8356dd0eb5b87ac595be1eaa6a3a49ab85ad2` | API 26 下载筛选、3 首 6 个成品、播放、窗口。API 20 配对、原文件、发现清理失败 |
| `d181d13d76c3215e0ade444776ecfc794790d1d5736829922a434ad5f2c1a2b5` | API 20 修复后 6 个原件、断线、取消、多格式和播放 |
| `80eb1a27a3c841e642a1505fab0e65c9ceb23e7de5b98301ed4469938e837b2d` | API 20 更新安装、双输出查重、在线分类检索和关闭 |

宿主执行 [tools/test.sh](../../harmonyos/tools/test.sh)。原有 207 项双端样例外，再从两个正式版各取 33 个下载规则样例。目录解析、草稿隔离、顺序、查重回执、多输出、文件身份与卷替换、硬链接、匿名暂存、重复目标保护、既有多值和封面保护回归通过。10 分钟 96 kHz、24 位合成 WAV 经过 FLAC 往返，解码样本一致。Apple 公开查询由模拟器单独实测。

服务在 macOS ARM64 通过 `go vet ./...` 及带数据竞争检测的 10 个测试，openEuler ARM64 实际运行同组测试。第 10 项成品互操作测试需要固定上游包和合成输入，未指定时会标明跳过。另有上游的进度测试。HTTPS 来源使用本地测试服务校验读取、范围、摘要和变更处理。没有连接第三方私人服务器。

从 [主工程构建说明](../../harmonyos/README.md)完成宿主测试，在 `harmonyos/` 执行以下命令。`OUT` 是独立的新目录，`FFMPEG` 指向宿主 FFmpeg，`LEGACY_ZIP` 指向[固定来源](../../harmonyos/docs/amdl-source-analysis.md)的原始归档。不要使用个人曲库。

```sh
python3 tests/make_fixtures.py "$MWB_TEST_ROOT/native/core_test" "$OUT/fixtures" --ffmpeg "$FFMPEG"
python3 tests/make_amdl_fixtures.py "$OUT/fixtures" "$OUT/source"
python3 tests/check_legacy.py "$LEGACY_ZIP" "$OUT/interop" "$OUT/fixtures"
cd service
go vet ./...
MWB_INTEROP_DIR="$OUT/interop/sample" go test -race -count=1 -v ./...
CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -trimpath -buildvcs=false -o "$OUT/mwb-amdl" .
```

把 `source/` 和 Linux 程序放入独立测试环境，从 `source/` 运行 `../mwb-amdl --share music --artifacts events.jsonl --public connection.json`，按[配对指南](../../harmonyos/service/README.md)连接。合成编号只在此测试服务中查找。用任务列表选择原件、多种格式，暂停后临时断开测试链路、恢复并重试。把结果单独取回核对，禁止上传连接文件或会话信息。

[源码复用](../../harmonyos/docs/amdl-source-analysis.md) · [分层说明](../../harmonyos/docs/amdl-architecture.md) · [任务接口](../../harmonyos/docs/task-api.md)

## 发布模式打包复测

从 `e3a6f98` 导出的鸿蒙工程使用外置构建区。宿主回归重新通过。`assembleHap` 生成 7,593,441 字节的调试 HAP。另用 `assembleApp` 构建了 release 模式 APP，编译日志明确缺少签名配置。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| 未签名 APP | 2,142,860 | `640be232e0679bbfa5348875566fea84ab6a7bfc88e3d1ef1de0596182ba8c79` |
| 同轮单独 HAP | 4,830,481 | `e25bdbd92af351236f4d707a046a9ddb9d2419479bb885c31384157931565c01` |
| APP 内的 entry-default.hap | 4,830,713 | `1eae8e74912e68274ba290f709467fdac1f54aa616e0beb569f5f790e2035679` |

两份 HAP 各有 20 个相同名称的成员。19 个内容完全一致，`pack.info` 由 542 字节重新排版为 774 字节，解析后 JSON 相等。新脚本 `MWB_BUILD_MODE=app bash tools/build.sh --offline` 在另一轮实际构建中复核通过。每轮打包时间及归档摘要可能不同。

API 26 全新安装上表最后一行的文件。主应用启动后进入指南，跳过、连接独立 openEuler 服务、全选 6 首、选择输出目录、队列 6/6 完成。取回的 6 个原件全部逐字节比对通过。保持连接关闭窗口，应用进程结束。服务端 Linux ARM64 程序 SHA-256 为 `d357c352d450f1f387fa87ec5ae7dd427db9d5f4ef4433bf0c25ffffcfdcb238`。

本轮安装命令使用 `hdc install`，针对独立的官方 PC 模拟器。尚未在用户 PC 上安装。自分发前还需对照[华为开发者中心版本说明](https://developer.huawei.com/consumer/cn/doc/App/agc-help-releasenotes-0000002271020145/)及[本地安装说明](https://developer.huawei.com/consumer/cn/doc/app/agc-help-local-installation-0000002825891543/)配置适用证书和 Profile。没有提交正式发布。

## Windows 下载目录与查重 · bbb72d3

- 宿主完整回归通过。双端各增加 18 个下载目录、6 个候选匹配规则样例。C++ 两种提交方式实测三种目录、同名歌词和文本保护、拒绝符号链接及父目录越界。Go 的 11 项测试含 MP3 ID3v2.3 / v2.4 和上游成品事件，macOS 数据竞争检查和 openEuler ARM64 实际运行通过。
- API 26 开发中 HAP `46bd2886272d438ef7a7e12558f00b233bfbdbac9a1758509a7d761168f7f0fa`。在合成的艺人及专辑目录里预先放入歌词，同名 WAV 和 FLAC 均改为 (2)，歌词保持原样。将两份成品移到其他子目录并改名，再次提交[识别为相同内容](screenshots/amdl-moved.png)，可以加入音乐库。只修改 WAV 的一个字节后[仅重新收取 WAV](screenshots/amdl-changed.png)。取回后核对手动修改的 WAV、原 FLAC、歌词及新 WAV，全部符合预期。
- 最后调试包 `89971129609bd05386ecf12df0629831da77fa4d44824d9eb73b05073d7533d7` 更新了目录按钮位置和异常处理。API 26 安装、启动及配对成功，最后一次自动输入合成专辑链接后读到空文本，尚需复测该版的专辑输出。开发工具仍提示 3 处系统媒体能力差异，运行时按能力选择。
- 从 `bbb72d3` 重新导出源码执行 `MWB_BUILD_MODE=app bash tools/build.sh --offline`。未签名 APP 2,152,664 字节，SHA-256 `32f8095948ef6fa883ed60b8981654f31ec93ac4ae05ebed01f32fcc8a93af7f`。内嵌 HAP `8575bbe12cd2f6646143cf3362af4f8f8076477611b7e2bebe4f073322f13e3d`。结构与程序内容校验通过，此份 release 包尚未安装。Linux ARM64 服务 `cd17cff4e62baf340f00b6086e575bf8aeea9cf6265d90a4b11776dd4d11b71d`。所有版本均无真机验收。
