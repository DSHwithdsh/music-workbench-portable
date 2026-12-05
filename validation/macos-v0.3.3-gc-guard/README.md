# GameControllerUI 断言对象闪退：定位、候选修复与对照 · v0.3.3

关联 [Issue #2](https://github.com/DSHwithdsh/music-workbench-portable/issues/2)。本目录保存 v0.3.3 正式包在 macOS 27.2.1 (26B131)、Apple Silicon（Mac16,10）上的复现记录、最小复现程序、候选修复和原版/候选对照结果。基线 DMG 的 SHA-256 为 `83c2abad8c237014ba133065b6249683e59783d63144de88547cf3116d3d9298`。

## 结论

四份 GameControllerUI `EXC_BREAKPOINT (SIGTRAP)` 报告（v0.3.2 一份、v0.3.3 三份）来自同一条触发链：

1. 手柄（DualSense）通过蓝牙接入 → 应用进程建立 GameController Session，GameControllerUI 载入并在应用内呈现 alert（应用日志 `(GameController) Alert Presented`）；
2. `GCUINavigationSession` 为该 alert 发出的 `AlertPresentationAssertion` token 留在进程的自动释放池里；
3. 应用失去前台（另一个应用被激活）→ 导航会话被拆掉，但 token 没有被 `-invalidate`；
4. Tk 主循环的自动释放池（`-[TKApplication(TKInit) _resetAutoreleasePool]`）排空 → token 的 deinit 触发 `brk #1` → SIGTRAP。

"退出后重新打开、没有操作"只说明应用当时在前台；两个必要条件是**手柄接入**和**随后失去前台**。

## 证据对齐（四份实机报告）

应用自身日志（`process == "MusicWorkbench"`、`subsystem == "com.apple.gamecontroller"`）与 `gamecontrollerd` 的 active process 日志：

| 报告 | 应用 PID | 手柄接入 | 崩溃 | 崩溃前失去前台 | 间隔 |
| --- | --- | --- | --- | --- | --- |
| v0.3.2 15:45 | 21466 | 15:45:09.118 `GCController 'DualSense'` 加入 | 15:45:11.0001 | 15:45:10.784 → 76363 | 0.22 s |
| v0.3.3 18:47 | 81306 | 18:47:22.659 | 18:47:24.0781 | 18:47:23.871 → 1261 (Finder) | 0.21 s |
| v0.3.3 18:48 | 81648 | 18:48:02.759 | 18:48:04.0840 | 18:48:03.905 → 1261 (Finder) | 0.18 s |
| v0.3.3 19:15 | 93085 | 19:15:17.531 | 19:15:19.1982 | 19:15:19.041 → 11684 | 0.16 s |

每次手柄接入时，应用内 Session 先枚举出键盘与两个鼠标，再加入 DualSense。

## 最小复现（同一系统）

| 程序 | 行为 | 结果 |
| --- | --- | --- |
| `tools/gctrap.m` | 创建 token 后直接释放 / 交给自动释放池 | `EXC_BREAKPOINT (SIGTRAP)`，codes `0x0000000000000001, 0x000000029fd6315c`，栈顶 `GameControllerUI +0xd15c @objc GCUINavigationSession.AlertPresentationAssertion.__deallocating_deinit + 132` |
| `tools/gctrap.m` | 先 `-invalidate` 再释放 | 不崩 |
| `tools/gctrap.m` | 保留引用不释放 | 不崩 |
| `tools/gctrap5.m` | token 进入自动释放池，1.5 秒后由下一个池释放 | 与实机报告逐帧一致：`AutoreleasePoolPage::releaseUntil + 204`、`objc_autoreleasePoolPop + 244` |
| `tools/gctrap5.m` + 守卫 | 同上，编译进 `native_gc_guard.m` | 不崩 |

结论：这是 GameControllerUI 断言对象"未 invalidate 即析构"的陷阱。应用侧无法替框架补做 invalidate（token 所属会话已被框架销毁，调用它本身可能再次陷阱），唯一不引入新风险的做法是不让该 token 析构。

## 候选修复

| 文件 | 改动 |
| --- | --- |
| [macos-v0.3/native_gc_guard.m](../../macos-v0.3/native_gc_guard.m) | 新增。GameControllerUI 载入时把 `AlertPresentationAssertion` 类的 `-dealloc` 换成空实现；因为该类在 dyld 通知时尚未注册，守卫会在主队列以及 0.2 s / 0.8 s / 3.2 s 后重扫。不调用 `-invalidate`，不改框架行为。 |
| [macos-v0.3/build_macos.py](../../macos-v0.3/build_macos.py) | `build_glass_bridge()` 的编译行加入 `BASE / "native_gc_guard.m"`。 |

代价：每次手柄接入泄漏一个 token 对象（框架对象，应用从未持有）。

## 候选包的构建

`tools/build_candidate.sh` 从正式 DMG 出发：用 v0.3.3 源码重新编译 `libWorkbenchGlass.dylib`（不加守卫时导出符号与随包 dylib 完全一致，110 个符号），替换进内部应用后重新签名、读取新的 `CDHash`、重建 `WorkbenchRuntime.dmg`、更新外层 `Info.plist` 的 `MusicWorkbenchRuntimeCDHash` 并重新签名外层应用。候选包与正式包只差这一个 dylib。

## 原版 / 候选对照（同一台机器、同一挂载方式、同一脚本、同一触发）

触发方式：两边都注入同一个 `tools/synth_trigger.m` 编译出的 `libsynth.dylib`（启动 20 秒后载入 GameControllerUI、创建 token、1.5 秒后交给下一个自动释放池）。该触发在隔离进程中已验证与实机崩溃逐帧一致。

### 第一轮（2026-12-05 03:42–03:48 UTC）

| 包 | 轮次 | 静置 | 结果 | 崩溃签名 |
| --- | --- | --- | --- | --- |
| 原版 v0.3.3 | 1 首次启动 | 34 s | 崩溃 | SIGTRAP `0x1, 0x29fd6315c`，栈顶同上 |
| 原版 v0.3.3 | 2 重新打开 | 33 s | 崩溃 | 同上 |
| 原版 v0.3.3 | 3 重新打开 | 33 s | 崩溃 | 同上 |
| 候选包 | 1 首次启动 | 60 s | 存活 | — |
| 候选包 | 2 重新打开 | 66 s | 存活 | — |
| 候选包 | 3 重新打开 | 63 s | 存活 | — |

候选包日志确认守卫生效：`[gcguard] GameControllerUI image added` → `[synth] token … created` → `[gcguard] neutralised dealloc of …AlertPresentationAssertion` → `[synth] handing the token to the pool that drains next`，随后没有崩溃。记录见 `records/original-synthetic.*` 与 `records/candidate-synthetic.*`。

### 复核（2026-12-05 13:44–13:51 UTC，屏幕未锁定）

| 包 | 模式 | 轮次 | 静置 | 结果 |
| --- | --- | --- | --- | --- |
| 候选包 | 普通启动 + 前台静置 | 1 | 182 s | 存活（期间 7 次前台切换，无手柄 Session 事件） |
| 候选包 | 合成触发 | 2 | 64 s / 62 s | 存活 |
| 原版 v0.3.3 | 合成触发（对照） | 1 | 24 s | 崩溃，签名同上 |

记录见 `records/final-*.*`。

## 普通启动 + 前台静置（无手柄接入）

3 轮（首次启动 1 次 + 重新打开 2 次），每轮 ≥181 秒，全部存活，进程内没有 GameControllerUI、没有 Session 事件。记录见 `records/phaseA-v033.*`。该轮期间本机于 03:11:50 进入锁屏，第 1 轮应用处于前台的时间为 03:09:58–03:11:50，第 2、3 轮在锁屏状态下运行。

## 未验证项

1. **手柄真实接入 + 失去前台**在候选包上的多轮结果。两轮对照期间两个 DualSense 都处于关机状态（`IOBluetoothDevice openConnection` 返回 `kIOReturnNotReady`）。
2. **v0.3.2 搜索框 SIGABRT**（15:47 报告）。根因方向：CPython 3.14 的 `_tkinter` 用 `tcl_tstate` 保存线程状态，`ENTER_PYTHON` 执行 `PyEval_RestoreThread(tcl_tstate)`，`tcl_tstate` 为 NULL 时直接 `_Py_FatalErrorFunc` → abort；搜索框 `mouseDown:` 进入 AppKit 鼠标跟踪嵌套事件循环后，Tk 后台循环投递的 `_runBackgroundLoop` 在主线程再次 `Tcl_DoOneEvent`，定时器回调在主线程已持有线程状态、`tcl_tstate` 已置空时进入。本候选修复**不涉及**该问题；`tools/searchfield_test.sh` 需要人工在解锁的屏幕上操作（原生搜索框未暴露在辅助功能树中，无法用脚本定位）。
3. **守卫的长期影响**：需要确认 GameControllerUI 后续 alert 的生命周期不受 token 泄漏影响。

## 工具

| 文件 | 用途 |
| --- | --- |
| `tools/repro.sh` | 正式包普通启动、退出、重新打开、前台静置、崩溃签名解析；`induce` 模式在检测到手柄 Session 事件时切换前台 |
| `tools/repro2.sh` | 原版/候选对照用的同一套步骤，支持 `idle` / `induce` / `synthetic` |
| `tools/ab_synthetic.sh` | 先跑原版再跑候选，轮数与静置时间一致 |
| `tools/build_candidate.sh` | 从正式 DMG 生成候选包 |
| `tools/synth_trigger.m` | 合成触发（注入用），复现"token 交给 1.5 秒后排空的池" |
| `tools/gctrap.m`、`tools/gctrap5.m` | 最小复现与守卫验证 |
| `tools/gcprobe.m` | GameControllerUI 类、方法与字符串转储（定位用） |
| `tools/searchfield_test.sh` | 搜索框鼠标交互测试（需解锁屏幕） |

脚本里的工作目录与 DMG 路径按复现机器写死，换机器需修改顶部变量。
