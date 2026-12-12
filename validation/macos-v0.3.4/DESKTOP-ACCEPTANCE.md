# 0.3.4 独立桌面验收

> 本文保留交接候选及其验收方法。新构建的实测结果见[发布复验](RELEASE-CHECK.md)。

仅在专用 Apple Silicon 测试机或独立图形会话执行。以下命令会打开工作台窗口；不要在正在使用的桌面运行。使用 APFS、合成数据和新的应用状态目录，不登录真实账号、不访问真实音乐库。此流程验证内层应用，不测试 PKG 安装或便携 DMG。

## 1. 核对候选并启动 GUI 验收

从仓库根目录执行。若换包，须同时更新 ZIP 和可信摘要，不能把下述结果归给另一份构建。

```sh
set -eu
zip="$PWD/macos-v0.3/build/local-candidates/candidate-wp_0xh91/MusicWorkbench-0.3.4-local-candidate-inner-runtime-static-only-arm64.zip"
sha=6eb742f58c2240ecff941f55bf261db7090b1ed5d7e4f91668a9cab30dfd4d70
printf '%s  %s\n' "$sha" "$zip" | /usr/bin/shasum -a 256 -c -
test "$(/usr/bin/uname -m)" = arm64
stage=$(/usr/bin/mktemp -d /private/tmp/mwb-desktop-034.XXXXXX)
/usr/bin/ditto -x -k "$zip" "$stage/APFS 中文 路径"
app="$stage/APFS 中文 路径/MusicWorkbench.app"
/usr/bin/codesign --verify --deep --strict "$app"
/bin/mkdir -p "$stage/evidence" "$stage/home"
printf '%s\n' "$sha" > "$stage/evidence/zip-sha256.txt"
printf '证据目录：%s\n' "$stage/evidence"
/usr/bin/sw_vers > "$stage/evidence/macos-version.txt"
status=0
/usr/bin/env -i HOME="$stage/home" PATH=/usr/bin:/bin:/usr/sbin:/sbin \
  MUSIC_WORKBENCH_ROOT="$stage/state" \
  "$app/Contents/MacOS/MusicWorkbench" --gui-smoke "$stage/evidence/gui-smoke.json" \
  > "$stage/evidence/gui-smoke.stdout.log" 2> "$stage/evidence/gui-smoke.stderr.log" || status=$?
printf '%s\n' "$status" > "$stage/evidence/gui-smoke.exit-code.txt"
test "$status" -eq 0 && test -s "$stage/evidence/gui-smoke.json"
```

保留整个证据目录：ZIP 摘要、macOS 版本、退出码、标准输出／错误，以及已生成的报告和截图。退出码非零或报告缺失时，命令返回失败；退出码为零也须检查报告，`callback_errors` 非空时不记为通过。

可从仓库根目录离线检查已保存的报告（`$stage` 和 `$sha` 沿用上面的值）：

```sh
macos-v0.3/.venv/bin/python -IB macos-v0.3/evidence/verify_desktop_report.py "$stage/evidence" --sha256 "$sha"
```

macOS 26 及以上使用默认的 Liquid Glass 校验；较早版本的回退验收加 `--fallback`。校验器会对照留存的 `sw_vers` 输出，避免将新系统上的材质回退误记为旧系统验收。脚本核对摘要记录、进程状态、六页覆盖、窄窗任务栏、正常退出及适用的原生排序证据；Liquid Glass 模式还核对任务页深浅色两张 PNG 的文件头及 SHA-256；这不验证截图内容或视觉质量，也不代表手动操作已通过。

## 2. 记录仍需手动操作的项目

|项目|通过条件|
|---|---|
|实际表头点击|点击下载进度表头可切换升降序，焦点与选中项仍属于原任务；切换标签页后两表各自保持排序。|
|实际 Finder 放置|仅拖出合成且已归档的普通文件；同卷拖到临时文件夹生成副本，源文件仍在。失败和待归档项不能拖出。|
|多格式成品的剪贴板与 Finder 定位|用合成队列记录指向同一首曲目的两份已归档文件（FLAC 为主文件，另有 AAC）。在单曲行选择「复制完整文件路径」，粘贴到测试文本框应得到两条不同的绝对路径，每条一行。选择「打开所在文件夹（定位文件）」应定位 FLAC。暂时移走测试用 AAC 文件后重试复制，只应得到 FLAC 路径。不要使用真实账号或音乐库。|
|键盘与中文输入法|用键盘进入链接框、输入并确认中文，追加链接后可撤销；发现页的回车、空格和 Command + 回车只作用于预期项。|
|VoiceOver 与焦点|记录系统版本和语音播报顺序；目标控件可用键盘到达，返回或恢复窗口后焦点落在可解释的位置。|
|旧系统与深浅色|分别记录系统版本、实际使用的材质，以及浅色、深色、最小宽度下的可读性和控件边界。|

每项记录通过、失败或未执行，以及对应的包摘要、系统版本和复现证据。PKG 的实际安装／升级、外层便携启动器和 exFAT 另立报告。