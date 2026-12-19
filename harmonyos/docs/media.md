# 本地音频组件与复现

HarmonyOS 目标使用公开的 ARM64 原生工具链，面向 HAP 生成库。宿主的测试驱动只用于合成素材与回归。所有实际处理都在应用进程的异步工作线程内完成，无需解释器、命令行 FFmpeg 或常驻服务。

| 组件 | 上游原版源包 | 目标用途与许可文本 |
| --- | --- | --- |
| FLAC 1.5.0 | [Xiph 发行源包](https://downloads.xiph.org/releases/flac/flac-1.5.0.tar.xz) | 整数 PCM 读写和校验。仅静态链接 libFLAC，保留 COPYING.Xiph |
| TagLib 2.3.2 | [TagLib 发行源包](https://taglib.org/releases/taglib-2.3.2.tar.gz) | 标签、封面与音频属性。按 MPL 分支使用未修改的库，附 MPL、LGPL 和随包 utf8cpp 的许可。源包内含 utf8cpp |
| FFmpeg 8.1.4 | [FFmpeg 发行源包](https://ffmpeg.org/releases/ffmpeg-8.1.4.tar.xz) | 未修改上游源码，链接私有名称的共享库。遵循 [LGPL 2.1 或更高版本](https://www.gnu.org/licenses/old-licenses/lgpl-2.1.html)，保留 LICENSE.md 和 COPYING.LGPLv2.1 |

## 构建方式

1. 在 `harmonyos/` 执行 `python3 tools/prepare.py`。三个 HTTPS 归档、SHA-256 和随包许可的复制规则都在[下载脚本](../tools/prepare.py)。离线时先放置相同文件名和摘要的源包到 `MWB_SOURCE_CACHE`，传 `--offline`。缓存里的修改会触发校验失败。开发时可在单独的专用副本中替换库并重新编译，校验标记用于自动准备上游原始源码。
2. `python3 tools/build_media.py` 使用 DevEco SDK 和 make。查看[全部 configure 及链接参数](../tools/build_media.py)。FFmpeg 的通用目标分支选 linux，实际编译器为 aarch64-unknown-linux-ohos-clang，使用 SDK 自带 musl 目标配置及 sysroot。没有使用宿主 Linux 库或把通用 Linux 可执行程序装入 HAP。`--host` 使用另一套构建目录，仅建立宿主测试用的静态库。
3. 目标代码使用四个带 `_mwb` 后缀的共享库。make 的 SHFLAGS 使 SONAME、依赖和 HAP 中的文件名一致，保留各库的符号导出表。设备包按正常项目链接流程生成。`tools/build.sh` 包括上述两步。重新构建、替换相同 ABI 的共享库并用自己的开发身份重新打包，需遵守设备调试和签名规则。
4. 目标配置关闭 GPL、nonfree、version3、自动探测、网络、所有 URL 协议和命令行工具。`FileIo` 只接受授权描述符，用 pread / pwrite 和独立偏移处理数据，拒绝打开引用的其他文件。应用不传入媒体解密密钥。
5. 本软件使用 FFmpeg 项目的库，遵循 LGPL v2.1 或更高版本。完整许可放在调试包 `resources/rawfile/licenses/`。正式分发前按 [FFmpeg 分发清单](https://ffmpeg.org/legal.html)核实页面声明、对应源码归档、构建脚本、重新链接途径、商店条款与所涉编解码器授权。在提供安装包的同一位置提供上述准确源包与脚本。项目维护者尚未确认发布，当前只做开发验收。

## 音频约束

- WAV 为 RIFF 整数 PCM。FLAC 采用流式读写。两者互转支持 8、16、24、32 位及单 / 双声道。ALAC 通过本地库读写单音轨 M4A，允许 16 或 24 位，8–192 kHz。转换到不支持的位深时停止。标准 WAV 的大小限制同样适用于需要 WAV 中间文件的任务。
- WAV、FLAC 与 ALAC 无损转码在暂存区写入标签并回读音频，逐采样比较。ALAC 的 24 位采样按 S32P 的高 24 位传递，拒绝非零的填充字节。再按实际扩展名发布新副本。
- AAC-LC 和 MP3 编码走系统 Native AVCodec。AAC-LC 使用 libavformat 按采样时基封装为 M4A，再回读时间戳与访问单元。具体范围和可变码率差异见[模拟器成品检验](../../validation/harmonyos-v0.1.0/system-codecs.md)。任何压缩格式的编码均不保证复制原容器的私有字段。受保护字段或封面不能按当前规则保留会停止输出。
- 输出文件与转码前暂存分开，源文件只读。大整轨需要容纳中间 PCM、压缩结果和目标副本的空间。系统或进程被强制终止时，最终复制阶段可能留下未完成副本。
