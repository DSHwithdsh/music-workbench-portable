# 在 Windows 上重建和验收工作台

使用 64 位 Windows 上的 CPython 3.14.7，并安装 Python 的 Tcl/Tk 组件。克隆完整仓库后，在仓库根目录打开 PowerShell。

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r packaging/windows/requirements.txt
.\.venv\Scripts\python.exe packaging/windows/build_extension.py --output build/v0.4.3-extensions
.\.venv\Scripts\python.exe packaging/windows/build_portable.py --output build/v0.4.3-portable
```

`--output` 指定尚不存在的目录。脚本默认下载已发布的 v0.2.0 便携 ZIP，验证 SHA256 后提取其中的工具、服务资源与许可。已有该 ZIP 时，把 `--baseline-zip <文件路径>` 加在最后一行即可使用本地副本。

Navidrome 独立 ZIP 和校验文件位于 `build/v0.4.3-extensions/`，不合入主程序包。本地验收使用「从本地 ZIP 安装」。正式发布时，将扩展 ZIP、安装器 EXE、便携 ZIP、可选的服务器助手 ZIP 和四份配套的 `.sha256` 一同放到 `v0.4.3+windows` 正式发布页。扩展中心根据当前 Windows 主程序版本查找附件。变更组件后先审查差异，按[组件构建与验收说明](../../docs/windows-navidrome.md)更新主程序的固定摘要，再重建两种 Windows 包。

构建器将 `src/*.py` 模块收集到两个 PyInstaller 程序，分别生成桌面入口和服务管理器，输出 `MusicWorkbench` 目录、便携 ZIP 和 SHA256 校验文件。依赖来源与源码摘要见包内 `BUILD-INFO.json`，文件校验见 `MANIFEST.sha256`。每次重新构建的文件哈希以当次生成的校验文件为准。第三方工具保留发行包的固定版本和相应许可。AMDL、FFmpeg 和 MP4Box 的 Windows 二进制沿用发行包中的构建，来源见 [第三方组件清单](../../THIRD-PARTY.md)。

## 验证新包

把 ZIP 完整解压到另一个可写目录，例如 `build/验收 便携版`。在解压得到的 `MusicWorkbench` 目录运行以下命令。测试报告和合成音频留在解压后的验收目录。

```powershell
$app = (Resolve-Path -LiteralPath '.\MusicWorkbench.exe').Path
foreach ($test in @('gui-smoke', 'self-test', 'tag-self-test')) {
    $report = Join-Path $PWD "$test.json"
    $check = Start-Process -FilePath $app -ArgumentList @("--$test", ('"' + $report + '"')) -Wait -PassThru
    if ($check.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $report)) {
        throw "Check failed: $test"
    }
}
```

`gui-smoke` 检查窗口初始化，`self-test` 实际编码 FLAC 和 AAC，`tag-self-test` 检查标签、封面、歌词及回滚。首次服务启动与实际下载按[使用说明](../../使用说明.md)另行验收。

开发时单独运行源码测试，可以在仓库根目录新开 PowerShell，把工具、配置和凭据目录都指向上面解压的临时副本。测试会生成合成音频，下面的环境变量只作用于本次会话及其子进程。

```powershell
$env:MUSIC_WORKBENCH_ROOT = (Resolve-Path -LiteralPath 'build/验收 便携版/MusicWorkbench').Path
$env:MUSIC_WORKBENCH_CRED_DIR = Join-Path $env:MUSIC_WORKBENCH_ROOT 'test-profile'
$env:MW_TEST_WSL_DISTRO = $null
$python = (Resolve-Path '.\.venv\Scripts\python.exe').Path
Push-Location src
try { & $python -X utf8 -m unittest discover -v } finally { Pop-Location }
```

## 构建安装器

安装 Inno Setup 7.1.1 并勾选简体中文语言文件。将 `ISCC.exe` 加入 PATH，或在命令后加 `--iscc '编译器的完整路径'`。在刚冻结的干净便携目录上运行。脚本验证清单及版本，在新目录中补写安装器标记并编译。[Inno Setup](https://jrsoftware.org/isinfo.php) · [安装器配方](../v0.2-local/installer.iss)

```powershell
.\.venv\Scripts\python.exe packaging/windows/build_installer.py --payload build/v0.4.3-portable/MusicWorkbench --output build/v0.4.3-installer
```

EXE 和对应的 SHA-256 校验文件在 `build/v0.4.3-installer/release/`。直接运行 EXE 为标准安装，`/PORTABLE=1` 用于复用安装器的文件选取及升级逻辑。修改快捷方式或卸载登记时，另在专用 Windows 用户或虚拟机中测试标准安装和卸载。

## 复跑发布验收

在登录的 Windows 桌面会话中运行。旧版仅用作隔离升级样本，使用 [Windows 0.4.2](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.4.2%2Bwindows) 的正式安装器。0.4.3 候选 EXE、ZIP 和校验文件来自本次构建。智能歌单的独立回环验收见[测试步骤](../../docs/windows-smart-playlists.md)。

```powershell
$previous = (Resolve-Path '.\downloads\MusicWorkbench-0.4.2-Setup-x64.exe').Path
.\.venv\Scripts\python.exe -X utf8 validation/windows/verify_release.py `
  --previous-setup $previous --previous-version 0.4.2 `
  --previous-sha256 a5bd0e9dfd6f57ee542e75583dd318304b3a0366bafc00504b2fba03c79d4b11 `
  --zip build/v0.4.3-portable/MusicWorkbench-0.4.3-Portable-Windows-x64.zip `
  --setup build/v0.4.3-installer/release/MusicWorkbench-0.4.3-Setup-x64.exe `
  --output build/v0.4.3-windows-check
```

脚本核对固定的 v0.4.2 SHA-256，在新目录静默执行旧版安装和新版覆盖升级。升级前会创建合成配置和旧版弹窗记录。安装副本和重新解压的便携副本都会验证源码、文件清单、平台日志、全部 GUI 页面、FLAC/AAC 编码、标签与封面保护。普通启动用例会短暂打开实际窗口，关闭更新弹窗后再次启动，检查同版本只提醒一次。最后以刚解压的工具目录运行源码单元测试。更换升级起点时，传入 `--previous-version` 和已核实的 `--previous-sha256`。

结果写入 `--output` 下的 `validation-windows.json`，失败步骤的日志保留在同一目录。可单独运行冻结登录协议回归。需要真实账号的在线下载另行验收。[v0.3.4 发布验收记录](../../validation/v0.3.4.json) · [冻结登录协议验证](../../validation/windows_login/README.md)

维护交接时，用上述脚本重新编译了 v0.3.3 安装器，并与已发行的 v0.3.3 便携 ZIP 一起复跑了验收。源码套件运行 163 项，两个发行变体各运行 95 项，三组均跳过同一项需要 WSL 实例的测试。记录中的 EXE 摘要对应这次本地重建，GitHub Releases 下载文件以发行页校验值为准。[重建验收结果](../../validation/windows/v0.3.3-installer-rebuild.json)
