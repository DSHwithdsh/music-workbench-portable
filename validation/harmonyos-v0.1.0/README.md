# 0.1.0 开发验收

本目录仅记录鸿蒙 PC 工作。初始基线为 `origin/main@0f78ed2`，无正式发行或签名声明。[技术报告](../../harmonyos/docs/feasibility.md) · [三端功能对照](../../harmonyos/docs/parity.md) · [交叉编译记录](toolchain.md)

| 验收层 | 起始状态 |
| --- | --- |
| 宿主与工具 | macOS 27.2.1、M4、16 GiB，RC20 上的 DevEco Studio 26.0.0.865 与 SDK 26.0.0.105 可执行 |
| 依赖探测 | libFLAC、TagLib、精简 FFmpeg 交叉编译通过 |
| PC 实例 | 官方 2in1 镜像 7.0.0.107（SP8），API 26，MateBook Pro 模拟器已创建 |
| 真机 | 初次 hdc list targets 为 [Empty]，未提供本应用调试签名、匹配设备或发布身份。真机安装、启动、硬件、外置盘及发布均待验 |
