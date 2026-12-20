# Navidrome 扩展安装测试

[模拟器实测记录](../../../validation/harmonyos-v0.1.0/extension-simulator.md)列出当前设备和结果。所有实验均用临时目录，模拟器只放合成数据。不要把测试包、证书、密钥、回环转发、账号或原始日志放进开发包。

## 只测传输

[独立检查包](make_project.py)用已有 HAP、配套插件和校验文件生成固定响应，在设备上执行真实的发布检查。它还可从 GitHub 读取一个公开校验文本。没有安装权限。[运行命令](../../../validation/harmonyos-v0.1.0/extension-release.md)。

## 在实际扩展界面验证安装

[调试工程生成器](prepare_lab.py)需要干净的 Git 工作区及已准备好的 SDK、Python、OpenSSL 和媒体源包缓存。它把必要的源码复制到新目录，使用独立包名 `io.github.dshwithdsh.mwbextensionlab`。仅在这份调试工程显示应用市场按需调试入口，并为插件请求使用本机测试服务。所有申请安装的操作仍由系统处理，不替换系统返回值。主程序的构建流程不会引用这个目录。

在 `harmonyos` 下执行。先设置 `LAB` 指向工程外尚不存在的目录，`DEVICE` 指向隔离的本机 PC 模拟器。运行前用 `hdc list targets` 核对目标。保持 `HOME`、`TMPDIR`、`MWB_SOURCE_CACHE`、`HVIGOR_USER_HOME` 和工具链环境均指向测试卷。

```sh
export PYTHONDONTWRITEBYTECODE=1
export LABID=io.github.dshwithdsh.mwbextensionlab
export TESTS="$PWD/tests/extension_probe"
python3 "$TESTS/prepare_lab.py" "$LAB"
cd "$LAB/harmonyos"
python3 tools/prepare.py --offline
python3 tools/build_media.py
python3 tools/build_plugin.py debug
ohpm install --all
hvigorw --mode module -p module=entry@default -p product=default -p buildMode=debug assembleHap --no-daemon
hvigorw --mode module -p module=navidrome@default -p product=default -p buildMode=debug assembleHsp --no-daemon
export HAP="$PWD/entry/build/default/outputs/default/entry-default-unsigned.hap"
export HSP="$PWD/navidrome/build/default/outputs/default/navidrome-default-unsigned.hsp"
hdc -t "$DEVICE" install -r "$HAP"
hdc -t "$DEVICE" shell aa start -b "$LABID" -a EntryAbility
```

### 应用市场按需分包

先让系统创建应用沙箱。按[华为按需分发调试说明](https://developer.huawei.com/consumer/cn/doc/doccenter-capabilities/store-moduleinstall-arkts/)测试有无调试文件两种情况。在空缓存时点「扩展中心 → 调试按需安装」，检查提示。然后放入与此调试主程序配套的分包，核对字节后再试。

```sh
export CACHE=data/storage/el2/base/cache/moduleinstall/navidrome
hdc -t "$DEVICE" shell -b "$LABID" mkdir -p "$CACHE"
hdc -t "$DEVICE" file send -b "$LABID" "$HSP" "$CACHE/navidrome.hsp"
hdc -t "$DEVICE" shell -b "$LABID" sha256sum "$CACHE/navidrome.hsp"
shasum -a 256 "$HSP"
```

API 20 PC 镜像如拒绝 HDC 在应用缓存中创建目录，在刚生成的独立调试工程里运行以下命令。测试副本会将自己的调试分包作为测试资源，首次启动时复制到应用级缓存并读回核对摘要。扩展仍要由应用市场服务安装。注意使用 `getApplicationContext().cacheDir`。直接使用页面的 `cacheDir` 会放到 entry 模块缓存，服务找不到该文件。

```sh
python3 "$TESTS/prepare_lab.py" --stage-market "$PWD"
hvigorw --mode module -p module=entry@default -p product=default -p buildMode=debug assembleHap --no-daemon
hdc -t "$DEVICE" install -r "$HAP"
hdc -t "$DEVICE" shell aa start -b "$LABID" -a EntryAbility
hdc -t "$DEVICE" shell hilog -x | grep MWBMarketCache
```

观察系统是否移走缓存文件、工作台能否刷新出分包、是否能打开。服务未响应时验证 10 秒提示、30 秒停止等待和重试。已开始的下载可继续报告进度。主工程的 `tools/test.sh` 另运行[计时测试](market.mjs)，模拟迟到回调、取消和正常下载。计时测试不能说明系统已经安装。

### 自分发插件

此项仅在具备相应权限的 API 26 设备运行。调试工程中只有[插件请求](FixtureHttps.ets)会通过回环服务。服务读取当前调试包及对应的 `mwbnavlocal.hsp` 和校验文件，三者不一致时不启动。它不会向 GitHub 写入任何内容。这里使用专门生成的临时 CA 和公钥摘要，设备信任设置保持原样。

```sh
hdc -t "$DEVICE" rport tcp:45442 tcp:45442
python3 -u "$TESTS/serve_lab.py" "$LAB/tls" "$HAP" "$PWD/.deps/mwbnavlocal.hsp" --seconds 1200 &
```

例如执行 `printf '%s\n' damaged > "$LAB/tls/case.txt"`，然后点「在线安装」。只在请求前更新用例。不要在传输中更改响应。调试服务仅处理六个固定路径，不代理外部请求。直链测试使用 `https://127.0.0.1:45442/test.hsp`。

| case.txt | 测试目标 |
| --- | --- |
| `missing`、`limited` | 404、429 均不请求附件 |
| `wrong-tag`、`duplicate` | 错平台或重名附件被拒绝 |
| `wrong-sum` | 校验文件本身满足发布记录，内容与主程序不符，不请求插件 |
| `damaged`、`short`、`too-large` | 文件改动、缺少或多出一个字节，不能交给安装器 |
| `bad-location`、`twice`、`offline` | 错误跳转、二次跳转、响应中断 |
| `slow-release`、`slow-sum`、`slow` | 分别将发布记录、校验文件或插件响应推迟 9 秒，点取消，再试正常响应 |
| `ok`、`direct` | 单次跳转、直接返回。通过校验后交给真实系统服务，单独记录系统是否接受 |

若系统接受安装，核对安装状态、打开、退出、重启、卸载确认和重装。若系统拒绝，检查插件仍未安装、无遗留暂存文件、可重试且主程序功能可用。不得将调试分包安装成功记作自分发插件安装成功。

结束后停止服务，移除本次转发和测试应用，删除本次实验生成的临时密钥。以下命令只用于上面单独创建的实验程序。

```sh
touch "$LAB/tls/stop"
hdc -t "$DEVICE" fport rm tcp:45442 tcp:45442
hdc -t "$DEVICE" uninstall io.github.dshwithdsh.mwbextensionlab
hdc -t "$DEVICE" fport ls
rm "$LAB/tls/server.key"
```
