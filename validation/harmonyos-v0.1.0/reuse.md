# Windows 和 macOS 原代码在 openEuler 上的复用验证

2026-12-19 UTC。目标是区分原生 HAP 的业务行为、可以原封不动在 Linux 解释器执行的代码，以及必须依赖桌面系统的进程和服务。只使用固定的 [Windows 95dc59f](https://github.com/DSHwithdsh/music-workbench-portable/tree/95dc59f41551221fd5b7d5ae0a5c0f763698c027/src) 与 [macOS 964782a](https://github.com/DSHwithdsh/music-workbench-portable/tree/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/src)，不以 main 代替正式版。

## 原实现能复用多少

[导出器](../../harmonyos/tools/reuse_rules.py)逐一读取两边固定提交的文件。以同名顶层函数的 Python 抽象语法树比较，忽略行号、注释和换行风格。导出时保留原函数文本，按模块重新列出必要的标准库导入。只有下表明确选中的 35 个函数和 1 个常量进入离线库，有差异即拒绝生成。函数相同不代表其模块依赖、类、全局变量或授权条件相同。

| 文件 | 两端相同函数数 / Windows / macOS | 选用的原函数 | 用途 |
| --- | ---: | ---: | --- |
| music_core.py | 14 / 19 / 21 | 6 | 链接列表、单曲与专辑、标准化、重复曲目、进度解析、失败筛选。另取 ERROR_LINE |
| music_catalog.py | 24 / 25 / 25 | 15 | 分享链接、搜索词变体、离线目录响应与专辑/歌曲标识。无请求和外部程序 |
| music_matching.py | 10 / 10 / 10 | 7 | 匹配评分、接近版本复核、TTML 和 LRC。无登录和联网 |
| music_library.py | 4 / 4 / 4 | 3 | 音质、专辑与曲目筛选 |
| extensions/navidrome/nd_manage.py | 8 / 8 / 8 | 4 | 曲目行、名称与歌单编辑条件检查。未连接服务器或操作歌单 |

AMDL 相关 `parse_links`、`download_item`、`find_library_duplicates`、`parse_download_line`、`failed_download_urls` 依次见 [Windows 第 296、322、337、369、425 行](https://github.com/DSHwithdsh/music-workbench-portable/blob/95dc59f41551221fd5b7d5ae0a5c0f763698c027/src/music_core.py#L296-L426)和 [macOS 第 353、379、394、426、482 行](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/src/music_core.py#L353-L483)。两个叫 `normalized` 的函数所属模块不同，分别保留。旧版链接列表仅识别专辑、歌单和单曲，原生客户端另支持艺人页和只保留资源编号的隐私边界，不用旧规则替换原生校验。

### 运行结果

| 条件 | Windows 原版目录测试 | macOS 原版目录测试 | 选出的共享函数 |
| --- | ---: | ---: | ---: |
| macOS ARM64，Python 3.9.6 | 18/18 | 18/18 | 9/9 |
| openEuler 24.03 LTS-SP3，Linux aarch64，Python 3.11.6 | 18/18 | 18/18 | 9/9 |

- 前两列分别运行原版 `test_music_catalog.py`，来自两个提交的原始文件与模拟数据，测试内容重复，不能合称 36 个独立场景。Windows 目录模块额外导入本版 `music_core` 与 `freac_engine`。两个发行版在不同 Python 进程运行。测试钩子拒绝网络连接、域名解析、下载请求和启动外部程序。
- 末列沿用两版 `test_v030_workflows.QueueTests` 中 3 个相同的原始方法，验证失败项筛选、专辑完整性与规范化、音质和字节进度。另有 [6 组组合回归](../../harmonyos/tests/portable_checks.py)检查分享链接、匹配歧义、目录、歌词、专辑和 Navidrome 展示模型。测试通过不代表所有分支均已覆盖。固定的 `origins.json` 可追到每个原函数的两端源码位置及导出的文件摘要。
- ARM64 Linux 使用 [Apple Virtualization](https://developer.apple.com/documentation/virtualization/running-linux-in-a-virtual-machine) 启动独立临时虚拟机，2 vCPU、1536 MiB、无网卡、无用户盘。使用 [openEuler 官方用户空间归档](https://repo.openeuler.org/openEuler-24.03-LTS-SP3/docker_img/aarch64/)的根文件系统和[同版内核](https://repo.openeuler.org/openEuler-24.03-LTS-SP3/OS/aarch64/Packages/) 6.6.0-132.0.0.111.oe2403sp3.aarch64，均按对应摘要核对。运行测试不需要 Docker 守护进程。此处的版本由实验选定，不能据此推断华为融合开发引擎实际下发的镜像版本。
- 这与[原生 HAP 的 207 项行为对照](candidate.md)互补。HAP 中依然是 ArkTS 与 C++，没有嵌入 CPython。Windows 的 WSL 与本机凭据、macOS 的 Docker 管理与钥匙串、两端的 GUI 和各自的进程生命周期不纳入这个库。即便两端 `download_command` 的构造逻辑相同，它也依赖外部程序及授权，本实验不运行下载器、连接账户或导出受保护内容。

### 复现

需要带两个提交对象的完整 Git 仓库。以下命令在 `harmonyos/` 执行。`OUT` 指向工作树外尚不存在的专用目录。

```sh
python3 -B tests/check_reuse.py
python3 -B tools/reuse_rules.py "$OUT"
python3 -I -B "$OUT/verify.py"
```

仅需要带到 Linux 的业务库时，复制 `$OUT` 即可。要复核原始两套测试可单独执行 `python3 -B tests/check_reuse.py --prepare "$KIT"`，将新建目录复制至隔离、无账号的 Linux 测试环境，再在目录内运行以下命令。

```sh
python3 -I -B offline.py "$PWD/windows-0.4.1"
python3 -I -B offline.py "$PWD/macos-0.4.1"
python3 -I -B portable/verify.py
```

测试目录按需生成，不随工作台安装或启用。无新接口写入两个正式版，后续共用改造需三端维护者共同确认。
