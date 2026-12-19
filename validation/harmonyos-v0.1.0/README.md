# 0.1.0 开发验收

本目录仅记录鸿蒙 PC 工作。初始基线为 `origin/main@0f78ed2`，无正式发行或签名声明。[技术报告](../../harmonyos/docs/feasibility.md) · [三端功能对照](../../harmonyos/docs/parity.md) · [交叉编译记录](toolchain.md)

| 验收层 | 起始状态 |
| --- | --- |
| 宿主与工具 | macOS 27.2.1、M4、16 GiB，RC20 上的 DevEco Studio 26.0.0.865 与 SDK 26.0.0.105 可执行 |
| 依赖探测 | libFLAC、TagLib、精简 FFmpeg 交叉编译通过 |
| PC 实例 | 官方 2in1 镜像 7.0.0.107（SP8），API 26，MateBook Pro 模拟器已创建 |
| 真机 | 初次 hdc list targets 为 [Empty]，未提供本应用调试签名、匹配设备或发布身份。真机安装、启动、硬件、外置盘及发布均待验 |

### 主窗口首次启动

2026-12-19 的第一轮工程构建中，SDK Clang 的未使用 --gcc-toolchain 参数被项目的 -Werror 提升为错误。仅针对目标端关闭该参数警告后重建，Hvigor assembleHap 成功，初版调试 HAP 为 1,403,685 字节，SHA-256 为 `69b68500621242d6c9d5d086d6a8d293d8ce60d0e7b83928c909a89d8cb67cf5`。这是早期工程探针，后续包另记。

模拟器冷启动，首次打开时桌面仍在初始化，aa 返回 10106102。待系统桌面就绪并处理桌面快捷方式提示后，hdc install -r 和 aa start 均成功。设备属性返回 2in1、emulator、26。检查主窗口 2090 × 1394，ArkUI 侧栏七个入口可见，Node-API 返回 libFLAC 1.5.0 和 TagLib 2.3.2 版本。此时没有验证文件读取或编解码。
