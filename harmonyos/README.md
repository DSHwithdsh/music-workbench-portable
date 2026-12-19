# Music 工作台 · HarmonyOS PC 0.1.0

原生 Stage / ArkUI / ArkTS 工程，C++17 媒体核心由 Node-API 加载，设备类型仅 `2in1`。本分支为开发版本。当前调试产物未签名，适用于模拟器验证。真机需要与设备、应用身份匹配的开发者签名。

[技术可行性](docs/feasibility.md) · [三端对照](docs/parity.md) · [验收记录](../validation/harmonyos-v0.1.0/README.md)

## 构建

在本目录执行。已验证 macOS ARM64 上的 DevEco Studio 26.0.0.865 及随附 HarmonyOS SDK 26.0.0.105。宿主还需 Python 3、curl、tar。还需可用的 make 和 C/C++ 命令行工具。首次联网准备约 14 MiB 的[开源依赖](docs/media.md)。已缓存源包可传 `--offline`，同时把 `MWB_SOURCE_CACHE` 设为三个原始压缩包所在目录。

```sh
export DEVECO_HOME="/Applications/DevEco-Studio.app/Contents"
bash tools/build.sh
```

若源码存放在 exFAT 卷，可将环境变量 `MWB_BUILD_ROOT` 设为同一外置盘上一个**专用空 APFS 目录**（可以是已挂载的 APFS 稀疏映像内目录），脚本将在那里隔离镜像源码、缓存、临时目录和构建输出。`project/` 是可重新生成的副本，每次构建同步源文件。不要指向用户原有项目。开发环境路径不写入版本库。

使用 DevEco Studio 时依次运行 `python3 tools/prepare.py`、`python3 tools/build_media.py`，再打开 `harmonyos/` 文件夹同步项目。设备管理器选择 HarmonyOS PC/2in1。调试包路径为 `entry/build/default/outputs/default/entry-default-unsigned.hap`。真机在本地为本应用配置签名，禁止提交证书、Profile、私钥、口令和带签名配置的 build-profile。没有项目所有者确认不打正式标签、不发行安装包。
