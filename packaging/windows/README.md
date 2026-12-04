# 在 Windows 上重建 v0.3.2 便携包

使用 64 位 Windows 上的 CPython 3.14.7，并安装 Python 的 Tcl/Tk 组件。克隆完整仓库后，在仓库根目录打开 PowerShell。

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r packaging/windows/requirements.txt
.\.venv\Scripts\python.exe packaging/windows/build_portable.py --output build/v0.3.2-portable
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

## 构建安装器

将 [v0.2 安装器的 installer.iss 和安装提示.txt](../v0.2-local) 复制到新的安装器构建目录，将重建结果中的 `MusicWorkbench` 文件夹复制为该目录内的 `payload/MusicWorkbench`。在此副本中创建内容为 `0.3.2`（末尾一个 LF） 的 `payload/MusicWorkbench/.music-workbench-installer`，并记录新文件的 SHA256 到该副本的 `MANIFEST.sha256`。用 [Inno Setup](https://jrsoftware.org/isinfo.php) 打开 `installer.iss` 并编译，成品放到该构建目录内的 `release`。本版使用 Inno Setup 7.1.1。

直接运行生成的 EXE 可测试标准安装。通过 `/PORTABLE=1` 可测试仅解包行为。若改动安装、卸载或升级路径，分别检查快捷方式、卸载登记和用户数据保留。
