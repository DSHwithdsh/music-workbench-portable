# 0.1.0 · 本地功能同一调试包的双系统复测

此页保留联网功能接入前的测试。主应用已新增网络权限，检索和下载见 [AMDL 验收](amdl.md)。

2026-12-19 UTC。下述对象是**未签名的原生 ARM64 调试 HAP**。运行目标为官方 MateBook Pro 规格的两个 2in1 模拟器。没有调试签名、授权实体设备或正式发布结果。

## 构建与身份

- 应用源提交 `d4f49b04ae6f1697e3a71b8b929dd2d0ba140258`。从 `git archive` 单独展开 `harmonyos/`，在外置盘上的全新 APFS 工作目录运行 [build.sh](../../harmonyos/tools/build.sh)，指定 `MWB_BUILD_ROOT`、`MWB_SOURCE_CACHE` 和 `--offline`。该参数只约束三份已校验的媒体依赖，首次安装构建工具依赖可能仍需联网。[环境](toolchain.md)为 macOS 27.2.1、Apple M4、16 GiB，DevEco Studio 26.0.0.865，SDK 26.0.0.105。
- Hvigor `assembleHap` 成功，34 项构建任务，Hvigor 用时 14.147 秒。保留媒体能力检查警告（`Files.ets:245`、`Playback.ets:104,181`），运行时检查 `canIUse`。另有未配置签名和 entry 模块 SemVer 提示。复查 `entry/oh-package.json5` 的 `version` 为 `0.1.0`，随附 Hvigor 插件的 `semver.valid` 返回同一版本。该警告原因尚未确定，未尝试 ohpm 发布，未影响两个模拟器安装。依赖编译耗时另计。
- [HAP 检查](../../harmonyos/tools/check_hap.py)通过。核对包清单、链接依赖、架构、许可文本、构建路径和版本。包名 `io.github.dshwithdsh.musicworkbench`，版本 `0.1.0`，版本码 10000。`debug=true`，`2in1`，`arm64-v8a`，最低 `60000020`（API 20），目标 `260000026`（API 26）。声明权限为 `FILE_ACCESS_PERSIST` 和 `PREPARE_APP_TERMINATE`，没有网络权限。
- `MusicWorkbench-0.1.0-harmonyos-arm64-unsigned.hap` 共 6,994,678 字节，SHA-256 为 `3949478a6fe350a1ff2dfad3719bf54eb003d0144dde6e25fa63d3d4534ad0a3`。与构建原件逐字节比较一致。两次安装均在开始前校验这个摘要。

## 宿主回归

[测试脚本](../../harmonyos/tools/test.sh)在同一源码下通过，见[输出节选](candidate-host.txt)。对照 macOS 105 项和 Windows 102 项命名、格式、归档与歌词规则。另测 80 段 CUE 和 16 次逐采样拼合、18 次 ALAC 往返、59 个 DSP 测例、13 组 AAC 容器解码对照与 39 次无效输入拒绝、12 路并发安全复制、播放和分享条件、存储与恢复、拖入与标签保护。两种配色各检查 20 组文本，最小对比度分别为 4.71 和 4.69。

[长文件实测](candidate-large.json)使用合成的 10 分钟、96 kHz、24 位双声道 WAV。345,600,044 字节 → 54,653,956 字节 FLAC → 345,600,044 字节 WAV。耗时分别为 3.762 秒和 3.584 秒，PCM 一致。宿主测得子进程峰值常驻内存 3,751,936 字节。模拟器的内存与后台表现另见[窗口生命周期](lifecycle.md)，不得当作真机性能。

## 安装与启动复现

两个镜像分开启动，检查设备属性、桌面就绪、应用包摘要。使用已授权模拟器的目标标识。首次运行可通过系统选择器选择[生成的合成曲库](../../harmonyos/tests/make_fixtures.py)并确认默认。覆盖安装时本轮保留此前设置的合成目录和授权。

```sh
hdc list targets
hdc -t "$TARGET" shell param get const.ohos.apiversion
hdc -t "$TARGET" install -r "$HAP"
hdc -t "$TARGET" shell aa start -a EntryAbility -b io.github.dshwithdsh.musicworkbench
```

| 项目 | API 20 · HarmonyOS 6.0.0.48 SP31 | API 26 · HarmonyOS 7.0.0.107 SP8 |
| --- | --- | --- |
| 安装、打开和配置 | 读取默认库 5 首。[设置](screenshots/candidate-settings-20.png)未提供沉浸光感开关，随后切到独立测试输出目录 | 读取默认库 5 首。[七页双主题](screenshots.md)均重新拍摄，设置可见沉浸光感，随后恢复跟随系统 |
| 播放与暂停 | [ALAC](screenshots/candidate-alac-20.png)进度到 1340 ms，暂停在 1638 ms，跳到约 9 秒后继续到 12 秒。另测 FLAC | [FLAC](screenshots/library-light.png)进度推进并可暂停，重开后播放时在 1439 ms 读取到进度 |
| 系统选择器与 FLAC | [2 项完成](screenshots/candidate-tasks-20.png)，5 首中 2 首符合预设 | [2 项完成](screenshots/tasks-light.png)，同一输入、同一预设。中文搜索“海岸线”返回 2 首 |
| 跨应用拖入 | [2 首转码](screenshots/candidate-drag-20.png)、1 个标签副本、2 段 CUE | [2 首转码](screenshots/candidate-drag-26.png)、1 个标签副本、2 段 CUE |
| 目录失效与恢复 | [出现断开提示](screenshots/candidate-disconnect-20.png)，拒绝空的同名目录，恢复 5 首 | [出现断开提示](screenshots/candidate-disconnect.png)，进度归零，拒绝空的同名目录，恢复 5 首 |
| 退出 | 标题栏关闭后进程消失，再次启动恢复原默认库 | 同样恢复原默认库，输出目录不变，再次关闭后进程消失 |

目录失效实验用测试工具临时移走模拟器中的合成目录，试听时约 5 至 6 秒后检查。原路径缺失或被同名空目录取代时均未连接成功。恢复原目录后重连。更换音乐库时会[询问是否设为默认](screenshots/switch-library.png)，仅本次使用的复测另见 [API 20 记录](emulator-20.md)。这里没有连接 USB 硬盘。播放只核对 UI、进度、状态与日志，没有实听真机扬声器。

## 每个系统取回 7 个成品

1. 通过系统选择器授权独立空目录。对曲库选用 FLAC、原采样率、原位深和压缩等级 5，得到 2 份。用独立 FFmpeg 8.1.4 解码输入文件与输出的首个音轨为交错 s32le，逐字节核对。
2. 从[独立拖放应用](desktop-input.md)向工作台的歌名输入框拖入同名 WAV、PNG 和 LRC。采纳建议后显示 5 项修改。拖入另一首歌，选择继续编辑，歌名与 5 项修改保留。预览后只写副本。再拖入 2 首 WAV 到转码页，最后拖入单个 CUE 和整轨，分别确认开始。
3. [拖入成品检查](../../harmonyos/tests/check_drag_exports.py)以 s16le 验证 2 首转换与整轨，另查标签、歌词和 PNG 原件。两系统同名成品全部用 `cmp` 比较，**7/7 逐字节相同**。[文件摘要](candidate-outputs.sha256)针对完整文件。下表的 PCM 摘要针对解码数据。

| 文件 | 字节 | 核对结果 |
| --- | ---: | --- |
| 晨光 #1 & 100%.flac | 756,542 | 30 秒 WAV → 44.1 kHz、16 位、双声道 FLAC，1,323,000 帧。PCM `0f3c7a4459c6b1b1dbe2614721cb4c5935b21f4bbadaabbc6824040456d91d34` |
| 远山.flac | 306,835 | 12 秒 ALAC → 44.1 kHz、16 位、双声道 FLAC，529,200 帧。读取歌名、艺人和专辑。PCM `1d01fd6da6b7df37c67db1ec5f88b19216519235f6ca9025af264a79f620c2dc` |
| 清晨的光.wav | 532,384 | 歌名、艺人、专辑、歌词和 PNG 均写入，PCM 未变 |
| 拖放样本 #1.flac | 82,267 | WAV → FLAC，132,300 帧，输入输出 PCM 相同 |
| 秋日.flac | 169,113 | WAV → FLAC，240,000 帧，输入输出 PCM 相同 |
| 第一部分.flac | 45,827 | CUE 的前 66,444 帧 |
| 第二部分.flac | 44,994 | 余下 65,856 帧。两段连接后的 PCM 与 132,300 帧整轨完全一致 |

## 本轮未覆盖

- 系统 AAC / MP3 的每台 25 组测试、隐藏窗口、查重、归档、断点恢复与模拟端首次安装在此前的分轮包完成，详见[验收索引](README.md)。同一调试包复测仅覆盖上列范围。
- 碰传的[合成回调检查](harmonyos-7.md)和[HTTPS 合成服务实验](loopback.md)使用独立测试包。真实手机、普通签名 HAP 直连同机融合开发引擎、AMDL、账户、在线匹配和 Navidrome 均未验收。测试结束已卸载独立验证端，移除转发，关闭两台模拟器。
