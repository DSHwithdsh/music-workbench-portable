# HarmonyOS 7 专项验证

2026-12-19，HarmonyOS 7.0.0.107 SP8，API 26，ARM64 PC/2in1 模拟器。工程的编译版本与目标版本均为 26.0.0，兼容下限为 6.0.0(20)。[版本对应关系](https://developer.huawei.com/consumer/cn/doc/doccenter-release-notes/upgrade-adaptation)与[跨版本调用](https://developer.huawei.com/consumer/cn/doc/harmonyos-releases/arkts-api-compatibility-warning-elim/)以华为文档和当前 SDK 为准。

## 沉浸光感

[启用说明](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-Guides/arkts-immersive-light-sense-enable/)和[组件适配](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-Guides/arkts-immersive-light-sense-component-adaptation/)对生效区域有要求。[Immersive.ets](../../harmonyos/entry/src/main/ets/adapters/Immersive.ets)先判断 API 版本，再通过 [uiMaterial](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-references/arkts-apis-uimaterial/) 检查设备与应用支持。在播放位置、试听音量、格式、排序、编码预设上使用原生材质。下拉按钮使用超薄材质和红色交互反馈，菜单使用厚材质。侧栏、日志、歌曲表格使用常规背景，避免逐行叠加滤镜。动效与渲染强度由设备和系统决定。

| 测试 | 观察 |
| --- | --- |
| [系统支持与开关](screenshots/immersive-settings.png) | 能力检查为真，出现可操作的开关。关闭后正常关窗并重新启动，仍显示「已关闭」。开启后恢复。 |
| [深色](screenshots/immersive-filter-dark.png)和[浅色](screenshots/immersive-filter-light.png) | 下拉菜单能透出下方选中行的颜色，标题、选项均可读。选择 FLAC 后显示 2 首。 |
| [同窗口关闭效果](screenshots/immersive-disabled.png) | 设置为 `Material.empty`，菜单恢复实色。红色操作、进度条和选中项仍保留。 |

开关重启测试使用 HAP `1c6d278291b5a51405338f6db119ac6738efe7208f319693e71beef67ad57476`，筛选测试使用 `6f059770f60e9225dc4e9cf0c1b7f418d129d3873de51f3d68af3ebc33a9b4a9`，截图使用补齐 `apiAvailable` 分支保护后的 `95a8980fd7461b89d2ff9fe36af3c02f52549b670b7f63eb325b84cc3f947d35`。没有测量真机帧率、GPU 功耗或逐种硬件档位。

## 碰一碰发送与系统分享

华为[碰一碰文件分享](https://developer.huawei.com/consumer/cn/doc/best-practices/bpta-application-knock-file-share/)区分窗口级文件分享与 26.0.0 的触点定位。普通 PC 发送的窗口注册从 6.0.0(20) 即已提供。使用 [Share Kit](https://developer.huawei.com/consumer/cn/doc/harmonyos-references/share-harmony-share/) 的窗口 ID、sendOnly、knockShare、share、reject、off，API 26 多读取 getInfo().coordinate。若有触点，需命中屏幕像素坐标下的曲目卡片。没有触点的普通模式仅响应该窗口的已确认曲目。真正跨设备传输需满足[手机与电脑准备条件](https://consumer.huawei.com/cn/support/content/zh-cn16073771/)，包括支持的硬件、系统开关和相同华为账号。两台 PC 互碰不属于本项。

- [分享单曲](screenshots/share-single.png)始终显示一个确定的文件名、格式、时长和大小。不读取批量勾选集。仅允许可验证的本地 WAV、FLAC、MP3 和 M4A（AAC/ALAC）。点击「碰一碰发送」才开启一次最长 60 秒的窗口监听。[等待状态](screenshots/knock-ready.png)显示倒计时，可主动停止。
- 来源与暂存使用独立文件描述符。复制前、后检查来源身份，逐块读取，SHA-256 复核副本。等待取消、失焦、离开页面、切歌或断开时注销并移除未交付的临时副本。系统接手后保留私有副本最多约半小时供接收方读取。进程被终止时下次启动复查剩余清理时间。系统面板拉起、请求提交、接收端已经保存是三个不同的状态。
- 宿主规则回归覆盖错误窗口、过期、重复使用、换盘、替换来源、越界、非法文件类型和非本地 URI。没有使用个人文件或向外部设备发送测试数据。

### 模拟器结果

早期自定义弹窗没有绑定组件上下文，首次点击时退出。改用闭包并反复开关验证。直接将已授权目录下的用户文件 URI 转交系统时，WAV 与 FLAC 均报 1003702002，分享服务记录 URI 代理授权失败及接收 URI 为空。按[应用文件分享](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/share-app-file)和[系统分享](https://developer.huawei.com/consumer/cn/doc/harmonyos-references/share-system-share)用本应用私有临时副本 URI、正确音频 UTD 以及桌面锚点。没有申请共享目录的代理授权。

- HAP `3586a5adebb368f32f12db69038c9e00c0c11d1b782d56367904902787b781d7`。5 首全勾选，当前曲为「01 - 晨光 #1 & 100%.wav」。[真实系统分享面板](screenshots/system-share-panel.png)仅展示这一个 WAV，显示 5.29 MB。通过系统「另存为」保存至独立的 MWB-Shared 合成目录，取回文件 5,292,044 字节，cmp 相同，SHA-256 均为 `3b736dda089c0d017338ec5f1b259ebcedf234d4844d7e079c2edf4c76e3d092`。
- 同包在「潮汐.flac」的确认页点击发送，窗口注册未抛错，倒计时从 60 递减。移走合成目录触发音乐库断开并关闭等待，放回原目录重新连接后能再次登记。未触碰手机，60 秒后[等待结束](screenshots/knock-timeout.png)，没有自动发送或再开启。另测手动停止和再次进入。真机触点精度、跨设备传输、接收字节及账号条件未验。

## 从手机接收

官方 [dataReceive / ReceivableTarget](https://developer.huawei.com/consumer/cn/doc/harmonyos-references/share-harmony-share/) 允许在 PC 窗口指定可接收的类型、数量和已存在的沙箱目录。每次用户开启接收时新建空目录，注册一个 `general.audio`，等待最长 60 秒。服务不提供预知文件大小的接口，接收前请确认内置存储空间。应用只读取该目录下独立枚举出的单一普通文件，检查回调 URI、文件格式、大小和身份。点击「加入工作台」后仅本次使用，不修改默认音乐库和输出目录，临时来源不写入中断恢复记录。用户可通过「整理」另存。取消、丢弃、退出会清理私有临时目录，异常退出在下次启动时清理。

- 应用 HAP `da1f072a92aed049ba57907ba144b16701ce7247baa431e1becc1c748ca6998d` 在[接收确认](screenshots/receive-start.png)点击开启后，注册没有抛错，[等待](screenshots/knock-receive.png)显示剩余 58 秒，停止后弹窗关闭。两端未登录华为账号。
- 独立诊断包 `io.github.dshwithdsh.mwbtransferprobe`，SHA-256 `ee8ee18d1aa1a031e8abbbe6925abc41ca8f1162e7341b6f8a8933238d13da21`。在同一台 API 26 模拟器调用 Share Kit 注册、注销，使用本地合成目标调用工作台的真实回调。系统组件位置、文件读写、UTD 记录、缓存清理均在模拟器内执行。手机、触点与发送方是测试输入。
- 7 组接收场景通过。发端取消、回调指向目录外、截断 WAV、额外文件、重复记录及伪装 FLAC 均未入库。有效 WAV 通过验证，明确接纳后工作台只增加 1 首临时曲目，默认库不变，关闭回收。已失效的回调不能重放。
- 4 组发送场景通过。触点落在卡片以外或原文件变化时拒绝，卡片内及未提供定位的窗口模式均得到与来源 SHA-256 相同的单一副本。不允许重复触发。首次安装弹出桌面快捷方式询问导致失焦时曾中断一次，选择「不添加」后重新启动测试包通过。
- 需要真机验证实际手机管理器能否向该窗口路由各格式、返回 URI 的形态、同账号认证、传输中断以及锁屏、熄屏与大文件场景。测试回调没有代替这些验收。

### 2026-12-20 复测

把主题与控件移到公共模块后重新生成诊断包。诊断工程只保留 entry 和 mwbkit，去掉扩展动态依赖，继续不申请权限。首次执行遇到 `FAIL receive valid no permanent library`。当前工作台默认启动到搜索页，接收入库要求已打开音乐库。更新测试步骤，退出新手指南并通过正常导航进入音乐库，保留产品侧的页面检查。

新诊断包 SHA-256 为 `80811e998254596b9277142c006fd891a995eeee92e563de520d3ee8fd726d69`。API 26 模拟器在独立包中完成 7 组接收和 4 组发送检查，最后输出 `PASS complete API 26`。同一份诊断包在 API 20 模拟器完成 7 组接收和 2 组发送检查，最后输出 `PASS complete API 20`。仍未连接手机，无法据此确认硬件碰传。

### 复现本地诊断

在具有相同 SDK 工具链的隔离构建环境执行。指定源码树之外的全新目录，使用同一组已验证的依赖源包。单独的测试 HAP 无工作台权限声明，诊断过程不触发其他应用或向设备发送数据。用指定的专用 2in1 模拟器安装，首次安装若被桌面询问打断，请在焦点回到应用后重开。

```sh
python3 tests/make_share_probe.py "$MWB_TEST_ROOT/transfer-lab"
cd "$MWB_TEST_ROOT/transfer-lab"
python3 tools/prepare.py --offline
python3 tools/build_media.py
ohpm install --all
hvigorw --mode module -p module=entry@default -p product=default -p buildMode=debug assembleHap --no-daemon
hdc -t "$PC_EMULATOR" install -r entry/build/default/outputs/default/entry-default-unsigned.hap
hdc -t "$PC_EMULATOR" shell aa start -a EntryAbility -b io.github.dshwithdsh.mwbtransferprobe
hdc -t "$PC_EMULATOR" shell hilog -x -T MWBTransferTest
```

最后一条应出现 `PASS complete API 26`。仅测试副本暴露注册回调，产品 HAP 检查脚本拒绝该诊断包的身份。

## 多文件夹与默认位置

[华为文件选择器](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-references/js-apis-file-picker/) 从 26.0.0 起提供 `allowsMulFolderSelection`。仅在添加音乐库时按版本和系统能力启用。选输出位置、设置默认位置仍使用单目录。API 20 和系统仅返回一条 URI 时，可在确认框中「继续添加」。多目录仅允许记住选定的一项。

API 26 商用 2in1 模拟器上，系统选择器两行高亮后实际回调仍为一条 URI，未证明一次原生多选。分别选择合成目录 Library-A 和 Library-B，再点「仅本次使用」，界面从 5 首增至 7 首、选中 2 首。默认 MWB-Audio 和输出 MWB-Guard 不变。临时改名 A 后只提示 A 断开，剩 6 首、选中 1 首。还原目录再检查连接，恢复 7 首。该测试只涉及模拟器文件系统。

## API 20 拒绝回调的兼容修复

使用与 API 26 相同的独立验证端 `ee8ee18d…` 在 6.0.0.48 SP31DEVC00E47R1P3 的 PC 模拟器运行。取消后，迟到的第二个接收回调等待超时，两次复现。隔离诊断显示读取 `harmonyShare.ReceivableErrorCode.NO_RECEIVABLE_ERROR` 时枚举对象为 undefined，同一台设备的发送拒绝值仍可读为 1。未使用真实手机、用户数据或账号。

[华为 Share Kit 接口定义](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-references/share-harmony-share/)和 SDK 26.0.0.105 的 `@hms.collaboration.harmonyShare.d.ts` 将该枚举标为自 6.0.0(20) 可用、拒绝码为 1。现向 `target.reject` 传入具有 `harmonyShare.ReceivableErrorCode` 类型的值 1，避免读取旧系统缺失的运行时对象。发送端仍使用其公开枚举。测试模拟对端同时核实收、发拒绝值。

修复版验证端 `8db45719f523daf8b3ba85822225f9c25387e1e6329835d755cec653ccb34910` 在 API 20 完成 7 个接收场景和 2 个发送场景，记录 `PASS complete API 20`。API 20 不测试 26 才提供的屏幕触点位置。这里验证了真实窗口登记、合成回调与文件检查，实际手机碰传仍需真机。

同一修复版验证端随后在 HarmonyOS 7.0.0.107 SP8 模拟器上输出 `PASS complete API 26`。接收场景有取消、越界、截断、额外文件、重复、扩展名不符与有效文件共 7 项。发送场景有触点在外、触点在内、位置未知和来源变化共 4 项。测试完成后卸载独立验证端。产品包的摘要与验证端不同，见[调试包复测](candidate.md)。
