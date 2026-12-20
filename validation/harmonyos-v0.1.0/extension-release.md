# 0.1.0 开发包与在线扩展

后续的[双系统模拟器复测](extension-simulator.md)记录了当前构建摘要、应用市场调试、在线安装失败与取消后的恢复。以下保留此前构建的结果。

2026-12-20 UTC。主程序只有一份，Navidrome 可独立加装，下载和本地音频处理可单独使用。下列文件为本地未签名开发产物，供 PC 模拟器验证。没有上传应用或发布鸿蒙正式版。

[扩展中心的在线入口](screenshots/final26-online.png) · [分包安装后](screenshots/final26-ready.png) · [安装服务返回的错误](screenshots/final26-plugin-failure.png) · [两种 HSP 的区别和分包验收](extensions.md)

## 安装路径

| 项目 | 当前状态 |
| --- | --- |
| 同一应用的系统分包 | 安装 `entry-default.hap` 后，运行 `python3 -B tools/navidrome_module.py install release/navidrome-default.hsp`。在工作台内「刷新扩展 → 打开扩展」，可启用和停用。移除前先正常关闭工作台，再运行 `python3 -B tools/navidrome_module.py remove`。该目录结构对应解压后的开发包。只有一台已连接的开发设备时可省略 `--device` |
| 应用市场按需安装 | 已接入系统接口。需要实际市场分发身份和可用服务。项目未上架 |
| 鸿蒙 7 自分发插件 | 在具备外部插件权限的设备点击「在线安装」「从文件安装」或「通过链接安装」。这三种方式最终都把核验后的 `mwbnavlocal.hsp` 交给系统。在 API 26 模拟器本地选取当前插件，仍得到 `17700101`。没有出现虚假安装成功状态。独立插件的安装、加载和卸载待具备该服务的真机验证 |

## 与 Windows 对齐的在线安装

[Windows 0.4.1 extension_host.py](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/src/extension_host.py)会查对应正式版、获取随包摘要、核对组件和固定摘要。鸿蒙端沿用了这个操作顺序。只接收本版本的原生 appPlugin。没有执行 ZIP 中的 Python 脚本。

- 用户点击「在线安装」才会发起[按标签查询](https://docs.github.com/en/rest/releases/releases#get-a-release-by-tag-name)，当前只认本仓库 `v0.1.0+harmonyos`。不读全局 Latest、不取最高版本、不接受草稿和预发布。不会上传 Navidrome 凭据、音乐库或下载记录。
- 每份正式发行需包含唯一的 `mwbnavlocal.hsp` 和 `mwbnavlocal.hsp.sha256`。校验文件内容为小写摘要、两个空格、文件名和换行。主程序固化插件的长度和 SHA-256。校验文件和插件本身还必须分别匹配 GitHub 记录的长度和摘要。
- [GitHub 附件接口](https://docs.github.com/en/rest/releases/assets#get-a-release-asset)可直接响应 200 或返回 302。仅在这里读取一次跳转。目标必须是受限的 GitHub HTTPS 附件主机和路径。禁止再次跳转，临时地址只在内存使用。手填地址、音乐来源和 Navidrome 登录仍禁用跳转。具体实现见[发行记录检查](../../harmonyos/entry/src/main/ets/core/ExtensionRelease.ts)与[官方附件读取](../../harmonyos/entry/src/main/ets/optional/OfficialPlugin.ets)。
- 首发前应先确定最终插件文件，签名会改变摘要。通过 `MWB_PLUGIN_PACKAGE` 提供已签名副本时，构建脚本先对照本次生成的归档成员，再生成校验文件和主程序中的固定摘要。主程序需随该组文件一起验证。脚本不会上传或发行。需取得项目所有者明确确认后再发布。

## 编译与核验

DevEco Studio 26.0.0.865，SDK 26.0.0.105，Stage，2in1，arm64-v8a，目标 26，最低 20。分别执行 `MWB_BUILD_MODE=app bash tools/build.sh --offline` 与 `bash tools/build.sh --offline`，校验模块、依赖、权限、客户端隔离、APP 成员和 SHA-256。release 行中的 HAP 与系统 HSP 从 APP 提取，debug 行为单独构建。两组不能混用。用调试插件的校验文件替换 release 对应文件，包检查脚本明确拒绝。

| 模式 | 文件 | 字节 | SHA-256 |
| --- | --- | ---: | --- |
| release | APP | 2261314 | `e9c102fd07b7c2016884b8c2c9b3aef9123fc51e60dddc3e06175d7b3b49cff3` |
| release | entry HAP | 4987295 | `7275b7e1a36adc766956261ba784ef4b5f545debd0a784d27f78d891c3b5a551` |
| release | navidrome HSP | 104806 | `aa3964482d3b74608fe1c7c3a08a1ccfca4c7143fc9ff22d56196ddb1eece018` |
| release | mwbnavlocal HSP | 105130 | `140b212f2dba2ffe46f2ffd2f8421c55c8db78be429a1d25b04dfa05d22cc98d` |
| debug | entry HAP | 7972020 | `874bd2f93e9fd7e15dc2fc835fd63463ff10d5f97b69a25d84311fba60616363` |
| debug | navidrome HSP | 240536 | `7d8af622a375e06ff11ebe4991b607dfdfc58a7585fb0c57cb9bbea8c4bcd28c` |
| debug | mwbnavlocal HSP | 241666 | `b88581905c73d611ac6d5cff853a314167cce3389c9e339f22650575cf0be216` |

API 26 模拟器安装表中的 release HAP。点击「在线安装」实际查询当前标签，返回 404，界面显示尚未发布，可从文件安装。无 HDC 端口转发，主程序按[公网清单样例](direct.md)下载合成音频，三种输出与同日该系统的记录逐字节相符。选择匹配的独立插件时系统返回 17700101。随后拒绝混入 debug 分包，添加正确的系统分包后开启、停用，保留曲库 3 个文件和已完成队列。退出后移除分包，主包仍可启动，下载入口可用。对成品再次计算摘要，三份都保留。

API 20 模拟器首次启动时系统仍锁屏，`aa start` 返回 10106102。桌面就绪后重试成功，未修改系统配置。在[没有外部插件配置的旧系统](screenshots/final20-before.png)隐藏在线、文件和链接安装按钮。网络清单同样取得《四个音符》，三种格式成功入库。系统输入法弹窗影响初次目录选择，退出弹窗后正常选定测试目录。加入同一系统分包、启用与停用后仍有 3 份成品和完成 1 / 1 的队列记录。退出并单独移除分包后，三份文件的摘要分别与[同日 API 20 记录](direct.md)一致，主程序重新启动并可打开下载入口。两个系统均未借助 HDC 网络转发。

## 附件传输测试

1. 宿主 [TypeScript 测试](../../harmonyos/tests/extension_release.mjs)覆盖平台与版本、重复附件、地址、CDN 限制、配套校验文件、长度和摘要。另有 [HDC 工具测试](../../harmonyos/tests/test_module_tool.py)，覆盖设备选择、进程未退出、设备不支持单模块卸载、主程序版本不符和卸载后复核。
2. 实际访问项目已有 [Windows 发行页](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.1%2Bwindows)中一个公开的 105 字节校验文本。公开 API 返回 302。SDK 26 的 net.http 使用 `maxRedirects=0` 时实测报 2300047。改用 RCP `autoRedirect=false` 读取首次响应，核对地址后再请求一次。成功读回并核对 SHA-256 `d358220a308560f7f0d7ce3d8310a29702c82ced8b813f363e48bf881d0a19a3`。没有下载或执行 Windows 扩展。此项由单独测试包运行，产品包不包含该附件编号。
3. [独立原生测试](../../harmonyos/tests/extension_probe/)从当前 HAP 与插件生成一套合成发布记录，实际调用产品的核对与传输逻辑，依次读取记录、校验文件和组件。用上述 105130 字节插件[验证通过](screenshots/extension-probe.png)，改动 1 字节后校验失败。公开文本测试同样通过。独立测试包仅使用网络权限，没有安装或加载插件的能力。同一份独立诊断包在 API 20 与 API 26 均通过本地和公开文本两项测试。API 20 主程序不提供自分发功能。测试包 SHA-256 为 `65a247978e5d56b2698447f2bebbb96dcbb8a943a401a2f8602373b296d4894b`。

在源码 `harmonyos` 目录准备开发环境后，可用以下命令复现。输出目录必须是未创建的临时目录。打开「组件传输验证」，先点「验证合成发布记录」，再按需点「联网检查公开校验文本」。合成记录不对外发布。

```sh
python3 -B tests/extension_probe/make_project.py "$CHECK_DIR" "$RELEASE/entry-default.hap" \
  "$RELEASE/mwbnavlocal.hsp" "$RELEASE/mwbnavlocal.hsp.sha256"
cd "$CHECK_DIR"
ohpm install --all
hvigorw --mode module -p module=entry@default -p product=default -p buildMode=debug assembleHap --no-daemon
```

## 解压后重新编译

从 `233a397` 的开发包取出源码、三份媒体源包和配套的未签名 `mwbnavlocal.hsp`。在新的隔离构建区设置 `MWB_SOURCE_CACHE` 指向包内的 `third-party`，`MWB_PLUGIN_PACKAGE` 指向已核验的插件，执行 `MWB_BUILD_MODE=app bash tools/build.sh --offline`。SDK 完整执行 90 个任务。未测试真实签名文件。

新 APP SHA-256 为 `f3133909ce20f17c51149ebb8eab27e6e1a9c12bb045deb8767d4d1d2888a8cd`，其 HAP 为 `43d607d54124d46904efca79d1f3fc7d278bff76132d5c63abd77b1239026378`，同包 HSP 为 `9325156c3234de97ccd3fa9825484377075702419ffb8a9f30c1f39524d51b7c`。独立插件与原生媒体库逐字节一致。两次生成的 `module.json` 资源编号、`resources.index` 和 `ets/modules.abc` 有差异。因此这次验证证明可以从源码构建，未达到整个 APP 逐字节可复现。

在 API 26 模拟器上使用重新编译的 HAP 和同批 HSP，成功[载入并启用](screenshots/clean-build-installed.png)、停用、返回下载页、正常关闭、单模块移除和重启。两个分包同为 0.1.0 发布模式。开发包工具在存在 `SHA256SUMS` 时额外核对所选分包的摘要。用同一套开发包的清单和原主程序测试，选到另一批 HSP 时工具拒绝安装，状态仍为未安装。再选回包内 HSP 后通过。此检查避免拿错同版本组件，不能代替系统验证或确认设备上主程序的来源。

## 其他回归

- 从 `b760fcd` 提交导出独立源码副本，在全新的测试目录执行 `MWB_LONG_TEST=1 MWB_TEST_SERVICE=1 bash tools/test.sh --offline`，同时指定 SDK、固定参考仓库、合成数据、FFmpeg 和依赖缓存。通过 207 项原有规则、66 个链接和任务样例、两端各 18 种下载路径与 6 个查重候选，以及主题、存储、标签、预设、更新、扩展、离线报告和直连回归。
- 600 秒立体声 24 位合成 WAV 共 345600044 字节。宿主转 FLAC 得到 54653956 字节，再转回 WAV，PCM 摘要相同。耗时分别为 3.85 和 3.498 秒。这是宿主结果，不反映鸿蒙 PC 硬件性能。
- Go 1.27.5 的 `go test -race -count=1 -v ./...` 使用合成报告和上游兼容样例，18 项通过，`go vet ./...` 通过。`CGO_ENABLED=0`、`-trimpath -buildvcs=false` 重新构建的服务逐字节一致。Linux ARM64 SHA-256 为 `a4d51cdbaa2c6572cb47e8eb538053c03d0e30559f41a4dd7b1673ff4997f545`，macOS ARM64 为 `226c0b6152271da908d9fced2e6ed4b24ffeb8ca7474fa99bb3d8147b2d56157`。
- 原生分享探针已在两代模拟器[重新生成并复测](harmonyos-7.md)。调试包和发布模式 APP 均通过编译和包检查。编译器仍提示部分设备可能缺少媒体能力、共享模块对网络权限的依赖及未配置签名。主程序声明网络权限，模拟器联网实测通过。

以上区分真实公网请求、合成发布记录、系统分包安装和自分发安装。未发布可供下载的正式插件，未验证真机。
