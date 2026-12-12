# 在 Windows 上重建和验收工作台

使用 64 位 Windows 上的 CPython 3.14.7，并安装 Python 的 Tcl/Tk 组件。克隆完整仓库后，在仓库根目录打开 PowerShell。

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r packaging/windows/requirements.txt
.\.venv\Scripts\python.exe packaging/windows/build_portable.py --output build/v0.3.4-portable
```

`--output` 指定尚不存在的目录。脚本默认下载已发布的 v0.2.0 便携 ZIP，验证 SHA256 后提取其中的工具、服务资源与许可。已有该 ZIP 时，把 `--baseline-zip <文件路径>` 加在最后一行即可使用本地副本。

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
.\.venv\Scripts\python.exe packaging/windows/build_installer.py --payload build/v0.3.4-portable/MusicWorkbench --output build/v0.3.4-installer
```

EXE 和对应的 SHA-256 校验文件在 `build/v0.3.4-installer/release/`。直接运行 EXE 为标准安装，`/PORTABLE=1` 用于复用安装器的文件选取及升级逻辑。修改快捷方式或卸载登记时，另在专用 Windows 用户或虚拟机中测试标准安装和卸载。

## 复跑发布验收

在登录的 Windows 桌面会话中运行。先取回旧版安装器，当前版本的 EXE、ZIP 及各自同名的 `.sha256` 可以来自上述重建目录，或来自本版本的公开发行页。[v0.3.3 旧版安装器](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.3.3/MusicWorkbench-0.3.3-Setup-x64.exe) · [v0.3.4 发布文件](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.3.4)

```powershell
$previous = (Resolve-Path '.\downloads\MusicWorkbench-0.3.3-Setup-x64.exe').Path
.\.venv\Scripts\python.exe -X utf8 validation/windows/verify_release.py `
  --previous-setup $previous --previous-version 0.3.3 `
  --previous-sha256 685373800aaf2b857b08601f90b2e5b0cd2974d9aebe54bea2e62d295f30039a `
  --zip build/v0.3.4-portable/MusicWorkbench-0.3.4-Portable-Windows-x64.zip `
  --setup build/v0.3.4-installer/release/MusicWorkbench-0.3.4-Setup-x64.exe `
  --output build/v0.3.4-windows-check
```

脚本核对固定的 v0.3.3 SHA-256，在新目录静默执行旧版安装和新版覆盖升级。升级前会创建合成配置和旧版弹窗记录。安装副本和重新解压的便携副本都会验证源码、文件清单、平台日志、全部 GUI 页面、FLAC/AAC 编码、标签与封面保护。普通启动用例会短暂打开实际窗口，关闭更新弹窗后再次启动，检查同版本只提醒一次。最后以刚解压的工具目录运行源码单元测试。更换升级起点时，传入 `--previous-version` 和已核实的 `--previous-sha256`。

结果写入 `--output` 下的 `validation-windows.json`，失败步骤的日志保留在同一目录。可单独运行冻结登录协议回归。需要真实账号的在线下载另行验收。[v0.3.4 发布验收记录](../../validation/v0.3.4.json) · [冻结登录协议验证](../../validation/windows_login/README.md)

维护交接时，用上述脚本重新编译了 v0.3.3 安装器，并与已发行的 v0.3.3 便携 ZIP 一起复跑了验收。源码套件运行 163 项，两个发行变体各运行 95 项，三组均跳过同一项需要 WSL 实例的测试。记录中的 EXE 摘要对应这次本地重建，GitHub Releases 下载文件以发行页校验值为准。[重建验收结果](../../validation/windows/v0.3.3-installer-rebuild.json)
