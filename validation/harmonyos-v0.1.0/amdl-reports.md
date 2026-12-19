# 工作台 0.4.1 成品接续与双系统复测

2026-12-19 UTC。模拟器、构建缓存、合成音频、独立 openEuler 测试机及回读文件均在外置开发盘。未采集真实音乐、用户报告、账号、配对资料或会话。

## 先复测交接包

从上一轮未签名 APP 解出 `entry-default.hap`，SHA-256 为 `8575bbe12cd2f6646143cf3362af4f8f8076477611b7e2bebe4f073322f13e3d`。代码基线 `bbb72d3`。分别卸载测试应用后重装，在官方 2in1 模拟器 HarmonyOS 6.0.0.48（API 20）及 7.0.0.107（API 26）启动。系统桌面未就绪时一次启动返回 10106102，桌面就绪后重试成功。未测试真机或正式安装渠道。

两套系统均连接同一独立 openEuler ARM64 测试服务，导入 `AMDL_ARTIFACT::` 合成记录。用 Shift 切换英文后通过 UiTest 写入专辑链接，确认文本框实际值后提交。选中三首，取消原文件，选择 FLAC 和 AAC-LC 256k，保留默认目录与标签设置。将窗口从约 2090 × 1394 缩小到约 1564 × 1014 像素后，底部的选择目录、开始下载仍能操作。两个空输出目录各得到 6 个文件，队列各完成 3 / 3。恢复原窗口、断开连接后从系统标题栏关闭，进程退出。

[API 26 小窗口](screenshots/amdl-report-small.png) · [原始测试方法及边界](amdl.md)

| 合成曲目 | FLAC 字节（两代一致） | AAC/M4A 字节（20 / 26） | AAC 解码帧数（每声道） | 两代 AAC 逐样本最大绝对差（s16） |
| --- | ---: | ---: | ---: | ---: |
| 晨光 #1 & 100% | 756542 | 522486 / 522480 | 1324032 | 3 |
| 潮汐 | 616203 | 297028 / 297028 | 1153024 | 1 |
| 蓝色时刻 | 1061931 | 363387 / 363380 | 707584 | 1 |

- HDC 回读，独立 FFmpeg 8.1.4 使用 `-v error -xerror -map 0:a:0` 解码全部文件。FLAC 成品在两代系统间逐字节相同。与各自源文件比对 PCM，晨光 44.1 kHz / s16le 的 SHA-256 为 `9b3052e314bdb1b2fee6400a8aafdac02570bdeb7f4d14048749c222c0703474`，潮汐 48 kHz / s16le 为 `5793a444a5fc8563fd8f8b9b52881768acafa58e22e2c771f52cb96574f79f90`，蓝色时刻 96 kHz / s24le 为 `e8433974468a5f081603e4fc6a383a7cd5ca30f411c69e87172c9371f87b980e`，各自一致。
- 系统 AAC 编码的音频包也有差异。用 `-c:a copy -f adts` 比较，并解码为 s16le 对齐比较。两代解码帧数相同，三首波形相关系数均大于 0.99999998。结果仅描述本次合成样本，未定位编码差异的具体原因，也不据此宣称有损编码无损。
- 主机 `core_test inspect` 确认两种格式均保留潮汐的两个艺人、专辑艺人和 1807 字节封面，未自动给没有标题标签的晨光写入标题。

## 用两端正式版代码生成验收输入

[Windows 95dc59f](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/src/music_core.py#L976) 和 [macOS 964782a](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/src/music_core.py#L1078) 都在 `after_download` 之后写入 `downloads[].verified`。仅凭 `folder`、`results` 或下载器临时事件无法保证找到归档后的有效成品。

[独立输入生成器](../../harmonyos/tests/reference_reports.py) 从两个固定 Git 提交中提取链接解析、`file_hash`、构造 `record["verified"]` 的原语句和 `Pipeline.report_snapshot`。只在合成 WAV 上运行，并替换最终路径前缀模拟迁移。未启动两端的 UI、下载器或在线会话。每个报告有两份校验记录、一条无校验值的跳过记录，音频目录另有一份未列入报告的文件。

```sh
# 从 Git 仓库根目录运行。TEST_ROOT 指向专用临时目录
python3 -B harmonyos/tests/reference_reports.py "$TEST_ROOT/reports"
cd harmonyos/service
go vet ./...
MWB_REPORT_TEST_DIR="$TEST_ROOT/reports" go test -race -count=1 -v ./...
```

宿主 macOS ARM64 竞态检测通过，另以 `CGO_ENABLED=0 GOOS=linux GOARCH=arm64` 构建，送入独立 openEuler 24.03 ARM64（内核 6.6.0-132.0.0.111.oe2403sp3.aarch64）。两边均额外提供既有的上游合成事件 `MWB_INTEROP_DIR`，15 项顶层测试全部通过，含两平台报告的 HTTPS 元数据、建任务、区间传输及最终确认。未提供该上游样本时对应测试会跳过。Windows 与 macOS 报告生成的便携清单逐字节相同，SHA-256 为 `f150ac867f222b10f01940d86757cfab17ab774d260ede4870d712bb3c009b13`。

测试还覆盖根目录前缀误匹配、旧盘符、隐藏目录、链接、变更摘要、重复记录、拒绝覆盖已有清单和出错后禁止退回全盘扫描。首测发现无专辑标签时会把任务子目录名作为专辑名返回，已取消带校验值输入的目录回退。服务在建立索引和准备传输时均核对报告校验值。

## Windows 报告到鸿蒙 7

在上述独立 openEuler 测试机运行新版服务，`--share /reports/music --report /reports/windows-0.4.1.json --report-root 'D:\音乐 Out'`。通过受限的本地虚拟机通道和 HDC 反向端口转发访问，不依赖公网。API 26 安装同一 release HAP，选择连接文件并配对。查询合成专辑 420，[出现两首](screenshots/amdl-report-links.png)，第三份未列入报告的文件未出现。选择“原文件”，队列完成 2 / 2，HDC 回读后用 `cmp` 与原件比较一致。

| 文件 | SHA-256 |
| --- | --- |
| 晨光.wav | `7eaf914fdc347f5a89f700b742651158080b6eb660ea57dff057fbfb55d120b4` |
| 潮汐.wav | `6f7963aa5458ad2616c5ba4b780c2a0a9796e25b9e4d2df2a2224eb380d6849f` |

这是已有文件的检索、传输和归档。没有用真实 Apple 下载器获取歌曲。融合开发引擎实际共享盘、无 HDC 的 localhost、硬盘热拔插、系统签名和真机安装仍未验收。
