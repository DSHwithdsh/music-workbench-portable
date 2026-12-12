# macOS 0.3.4 本地验收记录

[后续发布复验与问题定位](RELEASE-CHECK.md)记录交接后的检查。下文保留交接时的本地产物和状态。

正式基线仍为 0.3.3。当前双层 DMG 已通过静态验证、只读镜像和 exFAT 副本离线启动复验。下列媒体专项及双实例并发记录来自历史版本（ZIP `eb49222f…`）。未启动图形界面或发布；各层证据不互相替代。

[CUE 分轨专项报告](../../macos-v0.3/build/local-candidates/candidate-oa0m5fmw/source-cue-alac.json)：源码调用随包 FFmpeg，将 48 kHz、24 位双声道合成 WAV 按 GBK 中文 CUE 分为三首 ALAC。各轨分别为 58,880、61,440、28,480 帧，解码拼接后 892,800 字节 PCM 与原始音频逐字节一致。三首中文标题正确，重复执行均已验证并跳过。未覆盖 fre:ac 编码路径或图形界面。

[自动补全专项报告](../../macos-v0.3/build/local-candidates/candidate-oa0m5fmw/source-autotag-bundled-ffmpeg.json)：源码 `LocalWorkflowTests` 选跑 3 项，全部通过。使用随包 FFmpeg 生成合成音频，模拟目录匹配；验证 ALAC、FLAC 保留多值字段与已有封面，WAV 保留 RIFF 标题和艺人，以及读取期间发生外部编辑时停止写入。未运行在线下载或图形界面。

[音乐库与试听专项报告](../../macos-v0.3/build/local-candidates/candidate-oa0m5fmw/source-library-bundled-ffmpeg.json)：源码 `LibraryTests` 6 项通过、零跳过。随包 FFmpeg 实际生成和解码合成音频，验证索引、专辑筛选与曲序、隐藏暂存目录排除、解码失败和取消清理。系统播放器 afplay 使用替身，切歌、暂停及恢复仅验证控制逻辑，未实际出声。

[归档与跨卷专项报告](../../macos-v0.3/build/local-candidates/candidate-oa0m5fmw/source-organizer-cross-volume.json)：使用候选包 FFmpeg 生成合成 FLAC，源码 `OrganizerTests` 在系统临时目录通过 13 项，另将其中一项强制跨卷复跑。系统盘与 RC20 往返时，音频和 LRC 逐字节一致；目标已有歌词时停止移动，保留原文件与目标歌词。复跑不重复计入用例数。

[标签与歌词专项报告](../../macos-v0.3/build/local-candidates/candidate-oa0m5fmw/source-tags-bundled-ffmpeg.json)：源码 `TagTests` 调用候选 ZIP `eb49222f…` 中的 FFmpeg，20 项通过、零跳过。使用隔离目录和合成音频，覆盖标签、封面、同步歌词、备份还原、外部修改检测与写入冲突回滚。Python 网络连接已拦截。此组独立于冻结版 137 项离线测试，未运行 fre:ac 或验证在线歌词服务。

[发现页原生焦点回归](../../macos-v0.3/evidence/test_discover_focus.m)：11 项菜单与事件断言通过。以 Foundation 替身调用实际菜单快照生成、事件处理与 JSON 编码，验证原菜单保持不变、多选 ID 和点击目标、越界或未选行不生成菜单、页面隐藏或选区变化时忽略操作、双击行及键盘复制焦点。未创建 NSApplication；真实菜单生成与鼠标操作待独立桌面验收。复验时在 `macos-v0.3` 执行：

```sh
set -eu
w=$(mktemp -d)
clang -arch arm64 -mmacosx-version-min=13.0 -fobjc-arc -O2 evidence/test_discover_focus.m native_symbols.m -framework Cocoa -framework QuartzCore -framework CoreGraphics -o "$w/focus"
"$w/focus"
```

|层次|已验收|未验收|
|---|---|---|
|源码，无 GUI|140 项通过、零跳过、零预期失败。工具栏停止、打开输出目录及切换输出格式不再受已失效的搜索选区影响（已打包）。手动检查与保存设置、转码设置、自定义预设及目录层级保存失败时保留原配置并对错误提示脱敏（已打包）。专辑操作缺少专辑 ID 时不再回退到单曲；歌单链接为空时提示重新粘贴，不使用旧条目，恢复控件时下载歌单按钮仍禁用。iTunes 搜索、链接查询和元数据补全会跳过非对象条目、保留有效记录。主搜索失败且备用响应缺少结果列表或列表全为非对象时提示错误，合法空列表仍按无结果处理。下载前保存设置遇到磁盘错误时，恢复控件、标记待下载链接失败并显示脱敏提示；只有成功启动任务才自动切换到队列。下载或转码工作线程创建失败时恢复控件，待下载链接标记失败；发现页多选时，详情和展开专辑跟随选区内焦点。专辑或歌曲查询仅返回艺人记录时显示空结果并禁用下载；缺少曲目 ID 时跳过该曲目，查看时不跳到其他选中项。发现页切换曲目时清空缺失的标题和艺人，忽略异常发行年份；列表遇到空值、文本或负数时长显示「—」，继续显示后续曲目。空结果和歌单取消待加载封面，封面线程启动失败后切换曲目可继续加载。上述发现页修复均已纳入当前候选。任务与报告写入同时失败时分别脱敏，保留另一项错误提示。覆盖任务控制与服务退出、历史恢复与路径检查、标签回执、设置兼容、更新和原生桥接数据。代表性用例见[修复与证据对照表](AUDIT-TRACE.md)。|实际键盘事件、输入法、窗口焦点、VoiceOver。|
|最新内层候选 ZIP（6eb742f5…）|含双重错误分别脱敏、报告写入失败时保留统计、下载准备启动失败后可重试、目录搜索启动失败后可重试、单曲多格式路径复制、下载重试清理旧归档路径、历史任务详情兼容修复、未启动服务时的下载状态提示、下载准备错误脱敏、任务失败摘要、等待服务失败记录与下载取消修复，包内发布说明与工作区逐字节一致，已补充历史详情和重试路径。[140 项冻结离线自测](../../macos-v0.3/build/local-candidates/candidate-wp_0xh91/repeatable-frozen-offline-report.json)全部通过、零跳过、零预期失败；源码摘要与应用严格签名通过。见[构建清单](../../macos-v0.3/build/local-candidates/candidate-wp_0xh91/build-evidence.json)与[同一 ZIP 的无界面运行探针](../../macos-v0.3/build/local-candidates/candidate-wp_0xh91/offline-runtime-probes-stereo.json)：解析 9 个原生桥接符号；随包 FFmpeg 的 WAV→FLAC→WAV 回环保留 48 kHz、16 位、单声道及 12,000 帧，24,000 字节 PCM 一致；另通过 44.1 kHz、16 位、双声道及 11,025 帧的回环，左右声道不同，44,100 字节 PCM 逐字节一致。|没有调用桥接入口；应用界面、fre:ac／FDK AAC、完整转码流程及便携 DMG 尚未验收。|
|本地候选 PKG（feea4749…）|从上述 ZIP 打包；固定目标 `/Applications/MusicWorkbench 0.3.4 Candidate.app`，无安装脚本。展开后应用通过 arm64 和严格签名验证；683 个文件、43 个符号链接、88 个目录与原应用一致。见[安装包清单](../../macos-v0.3/build/local-candidates/installer-dyshppi9/pkg-evidence.json)。|PKG 未签名、未实际安装或升级，可能被系统拦截；内置 APFS 测试用途，无外层便携启动器。候选使用同一应用标识，单独的安装路径并不隔离用户配置。|
|历史内层 ZIP（428e1fcb…）|含任务运行期间的清理菜单修复、原生拖拽文件 URL 检查及服务退出回归；源码摘要和严格签名通过。[96 项冻结离线自测](../../macos-v0.3/build/local-candidates/candidate-m34ozw36/repeatable-frozen-offline-report.json)全部通过、零跳过，未初始化下载器。见[构建清单](../../macos-v0.3/build/local-candidates/candidate-m34ozw36/build-evidence.json)及[同一 ZIP 的无界面探针](../../macos-v0.3/build/local-candidates/candidate-m34ozw36/offline-runtime-probes.json)：独立 arm64 进程加载桥接库并解析 9 个符号，随包 FFmpeg 的 WAV→FLAC→PCM 回环 24,000 字节逐字节一致。|未调用桥接入口；应用界面、fre:ac／FDK AAC、完整转码流程和 DMG 尚未验收。|
|上一轮内层 ZIP（5762aa37…）|含跨库历史隔离及无效目录容错、原生表格刷新优化及排序验收用例、多选右键焦点修复、停止提示防覆盖、窄窗按钮优先布局、跨页进度条和停止按钮、准备进度、最近任务恢复、任务表排序、成品拖出和日志控件；源码快照摘要及严格签名通过。内层程序在 APFS 中文空格路径运行 [93 项冻结离线自测](../../macos-v0.3/build/local-candidates/candidate-o1drfnsu/repeatable-frozen-offline-report.json)，全部通过、零跳过，未初始化下载器。见[独立清单](../../macos-v0.3/build/local-candidates/candidate-o1drfnsu/build-evidence.json)。|同一 ZIP 的[无界面运行探针](../../macos-v0.3/build/local-candidates/candidate-o1drfnsu/offline-runtime-probes.json)在独立 arm64 进程解析 9 个桥接符号（未调用），随包 FFmpeg 的 WAV→FLAC→PCM 回环 24,000 字节一致。未验收应用界面、fre:ac/FDK AAC、完整转码流程或 DMG。|
|历史内层 ZIP（719a549f…）|含准备进度、跨页停止、最近任务恢复、任务表排序、成品拖出和日志控件；冻结及解压后严格签名验证，源码快照摘要与该轮工作区一致。见[独立清单](../../macos-v0.3/build/local-candidates/candidate-5kt_wvp5/build-evidence.json)。|内层程序从 APFS 中文空格路径运行 [91 项冻结离线自测](../../macos-v0.3/build/local-candidates/candidate-5kt_wvp5/frozen-offline-report.json)，全部通过、零跳过，未初始化下载器。同一 ZIP 的[随包 FFmpeg 合成 WAV→FLAC→PCM 回环](../../macos-v0.3/build/local-candidates/candidate-5kt_wvp5/ffmpeg-offline-roundtrip.json)逐字节一致。同一 ZIP 的[原生桥接加载探针](../../macos-v0.3/build/local-candidates/candidate-5kt_wvp5/native-load-report.json)在独立 arm64 进程解析了 7 个前端入口，未调用它们。未运行 fre:ac、FDK AAC、完整转码流程或 GUI；不可代替 DMG。|
|旧内层候选 ZIP（009d2fb7…）|arm64、严格签名、APFS 中文空格路径解压、四个工具探针、合成 FLAC 解码后 PCM 逐字节相同。|不含随后提交到工作区的统计、空闲轮询、草稿撤销、认证提示、队列失败原因改动。运行结果不自动归属于新包。|
|当前便携 DMG|[镜像](../../macos-v0.3/build/local-candidates/portable-b9izimf5/MusicWorkbench-0.3.4-local-portable-arm64.dmg) SHA-256 `decf2ad374c9725c56584a572031e1cd7e3520be7bf59f94b8df98bfec114042`。[双层静态校验](../../macos-v0.3/build/local-candidates/portable-b9izimf5/portable-static.json)通过，814 项与当前 ZIP 一致。|[本版启动器实测](../../macos-v0.3/build/local-candidates/portable-b9izimf5/portable-launchers.json)：从只读镜像直接运行、卸载镜像后从 RC20 exFAT 中文空格路径运行副本，均通过同一批 140 项离线测试，含工具栏旧选区回归。两次均零跳过、退出码 0、运行前后签名通过、内层自动卸载。图形交互待验。|
|上一版便携 DMG|[镜像](../../macos-v0.3/build/local-candidates/portable-f6yw9616/MusicWorkbench-0.3.4-local-portable-arm64.dmg) SHA-256 `ccb961cf2f37998b17d67962e122bd675095e0da69b3c6926df93d14355b5dc7`。[双层静态校验](../../macos-v0.3/build/local-candidates/portable-f6yw9616/portable-static.json)通过，814 项与当前 ZIP 一致。|[本版启动器实测](../../macos-v0.3/build/local-candidates/portable-f6yw9616/portable-launchers.json)：只读镜像直接运行、卸载镜像后从 RC20 exFAT 中文空格路径运行副本，分别通过同一批 139 项离线测试，均零跳过、退出码 0、运行前后签名通过、内层自动卸载。未验证图形启动。|
|历史便携 DMG|此前 EPERM 未复现。[本地候选镜像](../../macos-v0.3/build/local-candidates/portable-e13c2quo/MusicWorkbench-0.3.4-local-portable-arm64.dmg) SHA-256 `20b52037c3de581e80db0ec1f1b2a6910d9ca8055abf59aa4344a38699a5e872`。使用[隔离构建工具](../../macos-v0.3/evidence/build_portable_candidate.py)在 APFS 临时目录封装 ZIP `eb49222f…`。内外镜像校验、只读挂载与卸载、应用签名、arm64、启动器记录的运行时 CDHash、814 项载荷比对及说明文件均通过。[静态报告](../../macos-v0.3/build/local-candidates/portable-e13c2quo/portable-static.json)。|[启动器离线实测](../../macos-v0.3/build/local-candidates/portable-e13c2quo/launcher-offline.json)：从只读镜像中文空格路径运行外层启动器，观察到内层挂载，137 项通过、零跳过，退出码 0，内层自动卸载且挂载记录释放，外层由测试程序卸载。[exFAT 搬运实测](../../macos-v0.3/build/local-candidates/portable-e13c2quo/exfat-launcher-offline.json)：用 ditto 将应用复制到 RC20 的中文空格路径，卸载外层镜像后运行副本，启动前后严格签名检查通过，137 项离线测试通过，退出码 0，内层自动卸载并释放挂载记录。[同一 exFAT 副本双实例离线实测](../../macos-v0.3/build/local-candidates/portable-e13c2quo/concurrent-offline.json)：两进程分别使用隔离状态目录，各通过同一批 137 项测试。首个进程退出后，第二个仍运行，挂载记录未变；最后退出后自动卸载并释放记录。此结果不覆盖图形单实例唤回、Finder 拖放及不同 macOS 版本上的完整安装。|

## 待实机验收

[候选 PKG 安装验收清单](INSTALL-ACCEPTANCE.md)分别记录全新安装、与 0.3.3 共存和安装后启动；当前均未执行。

### 桌面交互

按[独立桌面验收指南](DESKTOP-ACCEPTANCE.md)核对候选包并启动验收，再用合成任务验证以下行为；不使用真实账号或乐库：

1. 在下载队列切换进度升降序，更新一条进度；核对选中项始终是原任务，再切换到转码成品并返回，确认两表分别保留排序。源码已补充 [AppKit 表头委托验收用例](../../macos-v0.3/src/mac_ui_acceptance.py)：用合成行检查升降序、进度更新后自动重排，以及切回下载队列后仍保留排序和选中 ID；不发送全局鼠标事件。桥接编译通过；该用例已纳入上表候选包，尚未在桌面运行。
2. 将已完成的合成文件拖到临时 Finder 文件夹；核对副本和源文件仍在，失败项和待归档项不产生可拖出的文件。[6 项原生文件 URL 断言](../../macos-v0.3/evidence/test_task_drag.m)已通过，覆盖中文空格路径、相对路径、空路径、目录、符号链接和缺失文件。用例不访问剪贴板或鼠标，实际 Finder 放置仍待验收。
3. 暂停任务日志滚动后追加多行信息；确认新行有时间戳、视图不跳转，恢复后定位到末行。切换至服务日志时确认任务日志按钮隐藏。
4. 从列表移除已完成项后，核对失败项仍可重试，且原音频和报告未删除。
5. 在任务准备、处理中切换到标签、音乐库和设置，核对进度模式、已完成量和停止按钮。源码中的 [`compact_task_strip` 桌面用例](../../macos-v0.3/src/mac_ui_acceptance.py)等待窗口实际达到最小尺寸，再用合成长文案检查按钮和进度条边界；同时检查进度从准备动画切换到 3/8、停止按钮禁用，以及任务结束后隐藏。该用例已纳入上表候选包，但尚未在桌面运行。

以上五项均已纳入上表所列的最新候选包。离线回归已通过，实际桌面操作尚未执行。最近任务报告容错、准备阶段中断本地查重校验、转码停止分类及归档失败显示也已纳入。

## 前端证据对照

[修复与冻结证据对照](AUDIT-TRACE.md)列出可定位的具体用例和剩余验收项，不替代原始 P0/P1/P2 清单。

|区域|已验证的行为|独立桌面补验|
|---|---|---|
|搜索与下载准备|重复请求合并、过期结果隔离、草稿保留、准备阶段取消。见[控制器测试](../../macos-v0.3/src/test_ui_ctrl034.py)。|真实键盘操作、原生与备用链接编辑器的撤销、输入法。|
|执行与退出|并发强停、超时区分、未开始链接取消、暂存文件保留。见[流水线测试](../../macos-v0.3/src/test_pipeline.py)。|窗口关闭时的真实任务退出与资源释放。|
|音乐库、标签、任务表|按标识保留选区，过期右键事件过滤，状态及拖拽路径传递。见[桥接测试](../../macos-v0.3/src/test_native_bridge034.py)。|焦点恢复、VoiceOver、各窗口宽度和深浅色；其他表格的排序未验收。|
|设置与服务引导|更新错误分类、预设回执、服务快照、非模态验证码提示。见[更新与控制器测试](../../macos-v0.3/src/test_app_updater.py)。|窄窗设置、真实下载服务登录、旧系统材质。|

## 当前候选的完整 SHA-256

|产物|SHA-256|
|---|---|
|[应用 ZIP](../../macos-v0.3/build/local-candidates/candidate-wp_0xh91/MusicWorkbench-0.3.4-local-candidate-inner-runtime-static-only-arm64.zip)|`6eb742f58c2240ecff941f55bf261db7090b1ed5d7e4f91668a9cab30dfd4d70`|
|[未签名测试 PKG](../../macos-v0.3/build/local-candidates/installer-dyshppi9/MusicWorkbench-0.3.4-local-candidate-arm64-unsigned.pkg)|`feea47499b1a3d879525dd5a5e888798d8c14502817bb5ce0cd375bea47ac24f`|

两项摘要已直接从产物复算；冻结自测和立体声探针报告均指向同一 ZIP，PKG 清单记录该 ZIP 为输入。构建清单的 67 个输入均与工作区一致，工具栏过期选区修复及其测试已打包。设置保存错误脱敏及其回归测试已打包。发现页右键菜单和双击按点击行定位的修改已打包；原生源码通过 11 项无窗口菜单与事件断言，实际鼠标交互待验。包内发布说明与工作区逐字节一致。

## 重建本地候选 PKG

在 `macos-v0.3` 下，用 Python 3.11+ 对可信静态 ZIP 执行：

```sh
.venv/bin/python -IB build_local_installer.py "$ZIP" --sha256 "$TRUSTED_SHA256" --output build/local-candidates
```

[构建脚本](../../macos-v0.3/build_local_installer.py)先核对输入摘要，再展开、检查安装路径和载荷、验证应用签名及架构。已用上表 ZIP [完整复跑](../../macos-v0.3/build/local-candidates/installer-dyshppi9/pkg-evidence.json)。该流程不安装或启动应用。也可对已交付的 ZIP 和 PKG 做独立静态复验，无需重新打包：

```sh
.venv/bin/python -IB build_local_installer.py "$ZIP" --sha256 "$TRUSTED_ZIP_SHA256" \
  --verify-pkg "$PKG" --pkg-sha256 "$TRUSTED_PKG_SHA256"
```

已用上表产物实跑：载荷、安装元数据、应用签名与 arm64 架构均通过；传入不匹配的 PKG 摘要时，在解包前退出。[安装包工具回归](../../macos-v0.3/evidence/test_local_installer.py)、[冻结复验工具回归](../../macos-v0.3/evidence/test_verify_frozen_offline.py)、[运行探针回归](../../macos-v0.3/evidence/test_offline_runtime.py)和[桌面报告校验回归](../../macos-v0.3/evidence/test_desktop_report.py)及[实装检查工具回归](../../macos-v0.3/evidence/test_installed_candidate.py)可在 `macos-v0.3` 目录一并运行，共 24 项（包括安装元数据异常、应用根目录为符号链接、解码 WAV 无效、PCM 不一致及左右声道互换）：

```sh
.venv/bin/python -B -m unittest evidence.test_installed_candidate evidence.test_local_installer evidence.test_verify_frozen_offline evidence.test_offline_runtime evidence.test_desktop_report
```

## 不打开窗口的定向复验

对已知可信的候选 ZIP，可在 `macos-v0.3` 目录运行下列命令。脚本会先核对摘要，再在临时目录解包，检查应用签名和架构，最后执行冻结版离线自测。报告包含被测 ZIP 的摘要，且不会覆盖之前的结果。若自测进程退出但未通过，脚本保留测试报告、退出码和标准输出／错误，并以非零状态退出。自测超时则保存超时秒数和已捕获的输出，不记为通过；两条失败路径均有[离线回归](../../macos-v0.3/evidence/test_verify_frozen_offline.py)。

```sh
.venv/bin/python -IB evidence/verify_frozen_offline.py "$ZIP" --sha256 "$TRUSTED_SHA256" --report "$NEW_REPORT"
```

[复验脚本](../../macos-v0.3/evidence/verify_frozen_offline.py)支持 `--expect-tests N` 核对用例总数，以及 `--require-no-skips` 要求报告明确列出零跳过和零预期失败。当前候选 `6eb742f5…` 通过了 `--expect-tests 140 --require-no-skips`。缺少跳过字段的历史包仍可用非严格模式复验。

[原生桥接和 FFmpeg 探针](../../macos-v0.3/evidence/verify_offline_runtime.py)可用同一可信摘要单独复跑，不启动工作台：

```sh
.venv/bin/python -IB evidence/verify_offline_runtime.py "$ZIP" --sha256 "$TRUSTED_SHA256" --report "$NEW_RUNTIME_REPORT"
```

在 macos-v0.3 目录运行（状态放入专用测试目录）：

```sh
work=$(mktemp -d)
MUSIC_WORKBENCH_ROOT="$work/state" .venv/bin/python -B src/mac_entry.py --offline-self-test "$work/report.json"
```

原生任务表的排序与拖拽 URL 共 10 项 Foundation 断言，可在 Apple Silicon 上用[统一复验脚本](../../macos-v0.3/evidence/verify_native_task_helpers.py)运行：

```sh
.venv/bin/python -IB evidence/verify_native_task_helpers.py
```

此脚本在临时目录编译并运行两个夹具，不打开窗口、不调用音频工具或访问剪贴板。

这不是全量自测。真实 fre:ac 测试可能在 Dock 出现图标；不要在使用者正在工作的桌面执行。六页 GUI、键盘与可访问性留给独立桌面；旧系统适配需要对应版本实机。下载队列和转码成品的原生表头排序已通过桥接编译及 [4 项 Foundation 排序断言](../../macos-v0.3/evidence/test_task_order.m)：数值升降序、同值稳定、进度变化后重新排序、缺失列。任务表已接入成品文件拖出：桥接测试覆盖已发布路径的传递和未完成行的排除，原生代码编译通过。实际 Finder 放置、表头点击、列宽和无障碍提示仍待桌面验收；其他表格的排序不列入发布说明。
