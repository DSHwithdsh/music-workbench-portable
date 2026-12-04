# 从源码到公开发行附件

v0.3.3 包含 Windows x64 安装器、Windows x64 便携 ZIP、Apple Silicon DMG，以及三个同名的 `.sha256` 文件。源码由 Git 标签标识，公开附件由文件名和 SHA-256 标识。[发行页](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.3.3) · [公开资产清单](../validation/releases/v0.3.3.json)

## 复核已发布版本

在新克隆的根目录使用 Python 3.11 或更新版本。下列命令按标签读取公开 API，核对指向的提交、六个附件及其大小和 SHA-256，下载三个校验文件并检查其内容。`--download` 还会逐字节读取三个完整安装文件并计算摘要；该过程只读取网络数据。

```sh
python tools/verify_release.py validation/releases/v0.3.3.json --download
```

追加 `--latest` 可检查此版本仍然是 GitHub 标记的最新版。归档清单内的 `latest` 字段记录交付时的状态。Windows 与 Mac 的旧版客户端各自使用对应的 `app_updater.py`，前者指向发布页，后者选择该版的 ARM DMG。

| v0.3.3 追溯点 | 证据 |
| --- | --- |
| Windows 包内源码与组件 | [BUILD-INFO.json](../BUILD-INFO.json)、[Windows 实装升级与便携验收](../validation/v0.3.3.json) |
| Mac 构建的源码提交 | [3ebd8b2](https://github.com/DSHwithdsh/music-workbench-portable/commit/3ebd8b2c4a1866fc3910b5b3c5df4b047d6e7858)，[正式 Actions 运行](https://github.com/DSHwithdsh/music-workbench-portable/actions/runs/47388600256) |
| Mac 已安装 DMG 与磁盘组合 | [最终报告](../macos-v0.3/BUILD-STATUS.json)、[可浏览的截图与验收资料](../validation/macos-v0.3.3/README.md) |
| 最终标签的源码提交 | [b3a1d02](https://github.com/DSHwithdsh/music-workbench-portable/commit/b3a1d02a75a71815384de786efd6814984183737)。此提交在构建提交上归档了 Mac 验收报告。 |

## 打下一版时

1. 在两个平台的 `app_updater.py`、打包配方、Mac bundle 版本和工作流产物名中核对版本号。用 `git grep -n '0\.3\.3'` 从当前基线定位版本引用；历史日志和验证报告保留其原版本。新增对应的根目录 `CHANGELOG-v版本.md`，分节标题沿用当前日志中的「通用」「Windows 安装版和便携版」「Apple Silicon Mac」，两端按标题过滤。
2. 按 [Windows 指南](../packaging/windows/README.md) 在独立目录生成 ZIP 和 EXE，检查普通启动、实际转码、标签保护、便携迁移及上一正式版覆盖升级。
3. Mac 完整构建可在 GitHub Actions 选择当前开发分支。以下是仓库的工作流文件名和已验证的输入示例，`main` 可换成已上传的维护分支。

   ```sh
   gh workflow run build-macos-v02.yml --ref main -f runner=xcode-27
   ```

   只检查 UI 时使用 `-f glass_only=true -f preview_runner=xcode-27`；只检查 Finder 和外置盘启动器时使用 `-f launcher_probe=true`。完整运行结果包括 DMG、系统盘及 exFAT 组合、正常退出和 Docker 安装验收。[工作流定义](../.github/workflows/build-macos-v02.yml)

4. 把经过测试的安装文件和对应 `.sha256` 从本次构建复制到空的发布目录。记录 Windows 与 Mac 的构建提交、运行 ID、报告和最终哈希。将资料归档到 Git 后，在拟发布的明确提交上创建新标签。
5. 在 GitHub Releases 为新标签建草稿。逐项选择三个实际验证过的安装文件及对应校验文件，核对附件摘要后同时发布。使用自己的 GitHub 登录授权。公开发布后从匿名连接下载，并用上一版本两平台的检查更新功能进行复核。保存采用 [v0.3.3 清单格式](../validation/releases/v0.3.3.json) 的新报告，供下一位维护者验证。

历史 GitHub Release、历史源码和本地构建记录的版本集合可能不同。核实公开可下载的版本时使用 [GitHub Releases](https://github.com/DSHwithdsh/music-workbench-portable/releases)。
