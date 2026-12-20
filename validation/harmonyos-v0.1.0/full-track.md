# 整曲下载、播放和片段识别

2026-12-20 UTC · Music 工作台 0.1.0 开发版 · 华为官方 PC 模拟器

**从 Apple Music 直接取得整曲文件仍未通过。** 实际搜到歌曲后点「下载」，工作台会在已连接的来源里找同一个歌曲编号。当前没有接入能从 Apple 导出整曲的服务。验证工作台自身下载时使用了程序合成的《落日回旋》，全长 3 分 12 秒。

| 实测内容 | 鸿蒙 6 · API 20 | 鸿蒙 7 · API 26 |
| --- | --- | --- |
| Apple 美国区《Nocturne》 | 查到 3:39，下载队列 0 | 查到 3:39，下载队列 0 |
| 公网 HTTPS 直连 | FLAC、ALAC、AAC 全部 3:12 | [三份成品](screenshots/full-direct26.png)，全部 3:12 |
| 独立服务传输 | 4 MiB 处出错，重试、[暂停](screenshots/full-pause20.png)、继续成功 | [同一处出错](screenshots/full-failure26.png)，重试、暂停、继续成功 |
| 30 秒文件声称是 3:12，另有真正的 30 秒短曲 | [拦住前者，保留后者](screenshots/full-duration20.png) | [拦住前者，保留后者](screenshots/full-duration26.png) |
| 重复下载已校验的同一整曲 | 跳过，未重复取正文 | 跳过，未重复取正文 |

## 自己试一次整曲下载

1. 安装开发包里的主程序，进入「下载与任务 → 音乐下载 → 导入已有下载 → 通过清单链接」。不需要登录、运行独立服务或安装 Navidrome。
2. 粘贴以下公开清单链接，令牌留空，点「读取并核对」。

```text
https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/3859ba67e141c691a24a939607727261cb4199fc/validation/harmonyos-v0.1.0/http-source/full.json
```

3. 选《落日回旋》，勾选「原文件」。要一起验证转码，可再选「AAC-LC 256k」和「ALAC · M4A」。指定一个空目录，点「开始下载」，完成后点「加入音乐库」。
4. 音乐库应显示每份都是 3:12。可将下载的 FLAC 与[公开的 FLAC 原件](https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/3859ba67e141c691a24a939607727261cb4199fc/validation/harmonyos-v0.1.0/http-source/rondo.flac)对比。两个 M4A 的编号跟选择顺序有关，校验脚本按实际编码识别。

## Apple 曲库实测

- 用基线包在两台模拟器上联网检索，选中美国区歌曲《Nocturne》，歌曲编号 `531446365`。从搜索结果点「下载」，未连接时保留链接，连接只提供测试曲的服务后提示「未找到可下载的歌曲」。没有生成音频文件，也没有取试听片段。
- 修复版在[鸿蒙 6](screenshots/full-apple20.png)和[鸿蒙 7](screenshots/full-apple26.png)再次按公开链接查询时，公网清单只包含合成曲。Apple 曲库仍能返回标题和 3:39。点「下载」后队列为 0，原目录文件及其摘要没有变化。这个结果仅说明所选来源没有相应文件，无法据此判断用户账户下的状态。
- 公开信息由 [AppleDirectory](../../harmonyos/entry/src/main/ets/adapters/AppleDirectory.ets) 读取，下载则交给 [Downloads](../../harmonyos/entry/src/main/ets/adapters/Downloads.ets) 匹配已有文件。参考 [Apple MusicKit](https://developer.apple.com/musickit/) 和 [Apple Music API](https://developer.apple.com/documentation/applemusicapi) 的曲库、资料库和播放能力。本轮未运行旧平台的下载器或 Wrapper，未登录、传递任何 Apple 账户资料或把合成曲与真实歌曲编号关联。

## 两条整曲路径

两个测试文件来自[同一段原创合成旋律](../../harmonyos/tests/full_track.py)，80 小节、每分钟 100 拍，最后一小节有独立收尾。单声道版本便于直接下载，双声道版本用来验证较大文件和断点恢复。以下为从两台模拟器取回的实际文件，详细摘要见[核验数据](full-track.json)。

| 来源和编码 | 声道、采样率 | API 20 字节 | API 26 字节 | 核验 |
| --- | --- | ---: | ---: | --- |
| 公网 FLAC 原件 | 单声道 22050 Hz | 2193776 | 2193776 | 逐字节一致 |
| 公网转 ALAC | 单声道 22050 Hz | 3245815 | 3245815 | 4233600 帧 PCM 全部一致 |
| 公网转 AAC-LC | 单声道 44100 Hz | 2840427 | 2840428 | 播放时间轴 8467200 帧 |
| 独立服务 ALAC 原件 | 双声道 44100 Hz | 9830442 | 9830442 | 逐字节一致 |
| 独立服务转 FLAC | 双声道 44100 Hz | 7874466 | 7874466 | 8467200 帧 PCM 全部一致 |
| 独立服务转 AAC-LC | 双声道 44100 Hz | 6281399 | 6279603 | 播放时间轴 8467200 帧 |

- 公网路径由 HAP 直接请求固定提交中的清单和文件。两次均关闭本机测试源，移除 HDC 端口转发，使用系统信任和空令牌。宿主另行核对公开清单、完整文件，以及最后 96624 字节的 HTTP 206 响应。
- 独立服务路径在隔离的 openEuler ARM64 虚拟机内运行 HTTPS 测试源和 Go 服务。HAP 经模拟器回环、HDC 反向转发及虚拟套接字连接。每台先收 16 个 262144 字节的分段，文件源在偏移 4194304 返回一次 503。失败时没有成品，API 26 上只看到同等长度的临时文件。点击「重试」从原偏移恢复，再点击「暂停」并确认分段数量不再增长，点「继续」直到完成。
- 去掉首字节探测后，两台模拟器的文件正文各从 0 开始一次，38 个成功分段连续覆盖第 0 至 9830441 字节。每台都只留下三份成品。再次提交同一批，显示「已有相同文件，内容校验一致」，没有新的正文请求。
- 四次下载取回的文件均检查标题、艺人、专辑、采样率、声道数、时间轴和完整解码。无损结果逐样本比较。AAC-LC 使用 256k 预设，实际码率由系统编码器决定。每份含 8270 包。首包预留 1024 帧，按 MP4 编辑列表正常解码得到 8467456 帧，含末尾 256 帧编码补齐。播放器时间轴均为 192 秒。脚本比较开头、全程和结尾的信号，未要求有损编码逐字节相同。
- 两台的双声道版本都在[音乐库](screenshots/full-library20.png)中逐份开始播放，再拖到尾段，读到 192000 毫秒。公网单声道 FLAC 未拖动进度条，两台都从 0 播到 192000 毫秒。[API 20](screenshots/full-end20.png) 共读到 32 个连续递增的进度值，[API 26](screenshots/full-end26.png) 共 31 个，最后一次读取分别在点击播放后 194.82 秒和 193.83 秒。仅将工作台的音量临时调为 0，结束后恢复为 40，不调整系统音量。验证的是播放器状态，没有测真机扬声器。

## 发现并修复的误报

在 API 20 上用 `2e56e46` 开发包复现。向工作台提供一份时长只有 30 秒的 ALAC，事件记录声明 192000 毫秒。文件本身完整，1530534 字节，1323000 帧，SHA-256 为 `1b09c10256289374183ba9a691b8b4c0f20e5326152834347eb0975047f5dbf3`。旧包显示「完成 1 / 1」，可加入音乐库。原因是当时只核对了文件字节、格式和音频有效性，遗漏了歌曲应有的时长。

修复后，服务和清单可传递独立的 `durationMs`。从 Apple 选歌时，客户端也可用当前所选地区、编号吻合的歌曲目录时长，多个参考值取较长者。保存前和按摘要复用旧成品前，文件比参考值短 **超过两秒** 时提示可能是片段。允许两秒误差是本次选择的工程容差，覆盖元数据取整和音频首尾差异。若有不同剪辑版本，需核对歌曲编号和时长。详见[规则和字段](../../harmonyos/docs/task-api.md#区分整曲和片段)。

1. 先在原输出目录复试，旧片段没有被当作「已跳过」的完整歌曲，原文件也没有被覆盖。
2. 再在两台模拟器使用空目录，同时提交上述错误片段和声明时长正确的 30 秒《短序》。两者使用相同的音频内容。两台都显示「完成 1 / 2」，只生成《短序》的原件、FLAC、AAC。重试错误片段仍失败，成品清单和摘要没有变化。
3. 正确的 192 秒曲目仍通过。测试还覆盖恰好少两秒、少两秒零一毫秒、未知时长、地区不同、歌单、专辑和错误字段。离线验收脚本能识别被替换的短文件、等长文件改动一个字节、分段丢失和重复。

### 仍需注意

如果来源和已匹配目录都没给出可信时长，工作台只能核对收到的文件。它无法单凭摘要区分完整短曲和预览，也不能靠这个规则识别填充静音、错误音源或伪造时长。服务查询到的文件数也不保证每个文件都是整曲。

## 复现和证据

在仓库的 `harmonyos` 下操作。`T` 指向专用临时目录，`FF` 指向 FFmpeg 和 FFprobe 所在目录。建议把缓存、测试目录和模拟器放在外置开发卷。复核公网样例时，`$T/public-results` 应是从模拟器取回的整个输出目录，里面只有工作台生成的「合成音源/整曲测试」及其三个文件。

```sh
python3 -B tests/full_track.py check-sample ../validation/harmonyos-v0.1.0/http-source \
  "$T/public-results" "$FF/ffmpeg" "$FF/ffprobe"
python3 -B tests/full_track.py create "$T/source" "$FF/ffmpeg"
python3 -B tests/full_track.py controls "$T/source" "$T/controls" "$FF/ffmpeg"
```

按[服务说明](../../harmonyos/service/README.md)用独立 ARM64 Linux 测试环境启动两次，前一次关闭后再运行下一次。测试源只监听本地回环。不要把临时访问文件、配对信息、证书或原始日志放入仓库。

```sh
# 短片段和真正短曲。使用空目录，选择两首和三种输出
./mwb-amdl-linux-arm64 --share "$T/controls/music" \
  --artifacts "$T/controls/events.jsonl" --public "$T/controls-link.json"

# 完整曲目。用新目录，启动仅供本次测试的 HTTPS 文件源
go build -o "$T/fixture" tests/https_origin.go
"$T/fixture" "$T/peer" --full-track \
  < "$T/source/music/落日回旋 #1 & 100%.m4a" > "$T/ranges.log" &
fixture_pid=$!
# 确认 "$T/peer/ready" 出现后运行。仅测试进程信任该证书
SSL_CERT_FILE="$T/peer/test.pem" ./mwb-amdl-linux-arm64 \
  --catalog "$T/peer/catalog.json" --origin "$(cat "$T/peer/address")" \
  --origin-token-file "$T/peer/access" --probe-origin --public "$T/music-link.json"
# 测试结束并关闭服务后，停止本次启动的文件源
kill "$fixture_pid"
```

完成配对后，在下载页检索并选择《落日回旋》。选择原件、FLAC、AAC-LC 256k，按上文步骤重试、暂停、继续。每次全新故障测试要重启文件源并使用新目录。将完整输出树取回到 `$T/results`，运行以下核对。

```sh
python3 -B tests/full_track.py ranges "$T/source" "$T/ranges.log"
python3 -B tests/full_track.py check "$T/source" "$T/results" "$FF/ffmpeg" "$FF/ffprobe"
```

## 环境和未验收项

- 开发机 macOS 27.2.1 ARM64，DevEco Studio 26.0.0.865，HarmonyOS SDK 26.0.0.105。目标为 `2in1`、`arm64-v8a`，最低 API 20、目标 API 26。镜像分别为 6.0.0.48、7.0.0.107。模拟器、构建副本、合成数据和虚拟磁盘位于 RC20。HAP 单独运行，无需 Navidrome。
- debug 和 release 均编译通过，使用未签名 release HAP 实测。Hvigor 对网络权限和部分设备的媒体能力有提示，主应用声明了 INTERNET。FFmpeg 和 FFprobe 8.1.4，Go 1.27.5，测试服务运行于独立 openEuler 24.03 LTS-SP3 ARM64。对既有测试源分别用临时访问令牌和匿名回环做首字节检查，两次各得到 3 个可用、2 个不可用。macOS 宿主直接运行同一临时证书测试时证书不受信任，未更改系统证书或关闭校验。相同 macOS 服务用系统信任检查公开整曲清单时成功索引 1 首。
- 宿主回归运行 `MWB_LONG_TEST=1 MWB_TEST_SERVICE=1`，指定 FFmpeg 和两端正式版参考源码，执行 `bash tools/test.sh --offline`。包含 59 组音频转换、29 组 AAC 时间轴、Windows 与 macOS 各 33 个下载解析样例和 600 秒 24 位 WAV → FLAC → WAV。服务运行 `go vet ./...` 与 `go test -count=1 -race ./...` 通过。
- **真机未验收**。独立 Linux 虚拟机使用开发转发，尚未验证华为 PC 融合开发引擎的直接同机连接。真实音频输出、休眠或重启后恢复、跨会话续传、外置盘热拔插和正式分发不在本轮结果内。只在同一进程和会话内验证暂停及重试。
- 完成后断开连接并移除端口转发。API 20 关闭窗口后确认应用进程已退出。最后一次停止 API 20 模拟器时，管理命令报告停止成功，启动进程返回 137。API 26 在长时间播放测试后点关闭，第一次检查时进程仍在，随后停止了模拟器。重启同一镜像后另做两轮空闲关闭，点击关闭后 0.59 秒、0.60 秒检查时均已查不到应用进程。重新启动后显示「未连接」，下载队列为 0。没有以空闲关闭推断活动任务中的退出情况。
