# 0.3.4 候选 PKG 实机验收清单

> 本文保留交接候选及其验收方法。新构建的实测结果见[发布复验](RELEASE-CHECK.md)。

**状态：尚未实机安装。** 当前候选 PKG（`feea4749…`）经 `pkgutil --expand-full` 展开，使用安装后检查器的 `compare_bundle` 与可信 ZIP（`6eb742f5…`）比对，[814 项全部一致](../../macos-v0.3/build/local-candidates/installer-dyshppi9/expanded-comparison.json)。这一步未运行安装器，未验证系统收据或正式版共存。

 仅在可恢复的专用 Apple Silicon 测试系统上运行。使用合成数据和测试账户；候选与正式版共用应用标识及默认配置位置，不要在日常账户中安装或启动。正式便携 DMG、外层启动器和 exFAT 迁移不在这份清单的验收范围内。

## 1. 安装前确认

- 以[验收记录](README.md)和对应 `pkg-evidence.json` 为准，记录 ZIP、PKG 的完整 SHA-256、macOS 版本和测试系统快照编号。
- 先按验收记录执行独立静态复验。不符则停止，不进入安装步骤。PKG 本身未签名；载荷中应用的签名验证不等同于 PKG 签名或公证。若安装器拦截，记录原文，不修改系统安全设置。
- 分开准备两个场景：全新测试环境；已有 0.3.3 正式版和合成设置的测试环境。记录安装前的应用路径、版本及配置摘要。第二个场景检查共存和配置保留，不把候选安装当作正式版原位升级。

- 在测试机安装前执行 `STARTED=$(date +%s)` 并记录数值，在同一终端执行后续校验。收据时间须落在安装开始至检查时刻之间，以排除之前同版本留下的旧收据。

## 2. 安装后只读检查

仅在专用测试系统实际完成安装后运行。下列命令读取应用及安装收据，不启动应用：

```sh
set -eu
app='/Applications/MusicWorkbench 0.3.4 Candidate.app'
test -d "$app"
/usr/bin/codesign --verify --deep --strict "$app"
/usr/bin/lipo "$app/Contents/MacOS/MusicWorkbench" -verify_arch arm64
/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$app/Contents/Info.plist"
/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$app/Contents/Info.plist"
/usr/sbin/pkgutil --pkg-info local.musicworkbench.candidate
```

版本应为 `0.3.4`，应用标识为 `io.github.dshwithdsh.musicworkbench`；安装收据应与候选包标识、版本和目标卷相符。已有 0.3.3 的场景还须确认旧应用路径、版本和安装前记录的合成配置未被安装器改动。若任一条件不符，保留安装器输出和系统版本，不记为通过。

### 安装后与可信 ZIP 比对

在专用测试机首次启动应用前，从 `macos-v0.3` 目录执行。`ZIP` 指向本次安装对应的运行时 ZIP，`SHA` 取自[验收记录](README.md)中该 ZIP 的完整可信摘要。保留 JSON 输出和退出状态。

```sh
.venv/bin/python -IB evidence/verify_installed_candidate.py "${ZIP:?}" --sha256 "${SHA:?}" --started "${STARTED:?}"
```

[只读校验工具](../../macos-v0.3/evidence/verify_installed_candidate.py)检查安装收据标识、版本、卷与位置，并核对应用目录、文件摘要、属主可执行位、符号链接、应用标识、签名和 arm64 架构。仅临时解压参考 ZIP，不启动应用。收据同版本时仍须保留本次安装器日志。

工具验证：4 项回归测试通过，包括收据时间边界、过期和未来时间。已只读抽查系统自带软件包的收据字段和时间类型；候选包的真实收据仍待实装核验。使用 ZIP `6489320d…` 和 PKG `e8f1cfb5…` 的临时解包载荷比对，814 个条目一致，签名及架构检查通过。该次比对未读取真实安装收据，不记为实装通过。

## 3. 分开记录结果

|场景|记录内容|当前结果|
|---|---|---|
|全新环境安装|安装器退出状态、候选路径、版本、签名、架构、收据|未执行|
|与 0.3.3 共存|两份应用的路径和版本、安装前后合成配置摘要|未执行|
|安装后启动与关闭|专用图形会话中的启动、正常关闭和测试配置保留；[桌面验收](DESKTOP-ACCEPTANCE.md)可作为交互检查参考，ZIP 验收结果不替代 PKG 安装后启动结果|未执行|

每个场景记录证据后恢复测试系统快照；不在日常系统上清理收据、覆盖正式版或删除用户设置。
