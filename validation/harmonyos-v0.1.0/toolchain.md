# 工具链探测记录

2026-12-19，官方 macOS ARM64 套件。`$SDK` 在下列探测命令中指 DevEco Studio 安装内的 `Contents/sdk/default/openharmony`，这是 HarmonyOS Release SDK 自带的 NDK 组件。产品目标为 HarmonyOS，使用同套件的 hms 与 openharmony 两部分。未以独立 OpenHarmony 发行物替代商业系统。

| 组件 | 实际版本或结果 |
| --- | --- |
| 开发机 | macOS 27.2.1（26B131），Apple M4 arm64，10 核，16 GiB |
| DevEco Studio / SDK | 26.0.0.865 / 26.0.0.105 Release，API 26 |
| Node / JBR / Hvigor / ohpm | 24.14.1 / 25.0.2 / 6.26.9 / 26.0.0.630 |
| CMake / 目标 Clang / 宿主 Apple Clang | 3.28.2 / 15.0.4（aarch64-unknown-linux-ohos） / 21.0.0 |
| hdc / Emulator | 3.2.0f / 26.0.0.402，2in1，MateBook Pro，3120 × 2080，304 dpi |
| 目录 | 代码在外置 RC20，编译区、临时目录、CLI 缓存、实例和新镜像在 RC20 承载的 APFS 稀疏映像内。既有 DevEco 用户配置和系统日志仍由工具管理 |

## 单独的移植探测

以下为从官方站点经 HTTPS 下载后的本地 SHA-256。libFLAC 还核对了上游公布值。源码与产物均在临时构建区，未将它们作为已验收的上架二进制。警告包括 SDK 编译器提示未使用 gcc-toolchain 参数，FFmpeg 未找到 pkg-config；未通过它自动引入宿主库。

| 输入 | SHA-256 | 结果 |
| --- | --- | --- |
| [FLAC 1.5.0](https://downloads.xiph.org/releases/flac/flac-1.5.0.tar.xz) | `f2c1c76592a82ffff8413ba3c4a1299b6c7ab06c734dee03fd88630485c2b920` | Ninja 30/30，libFLAC.a |
| [TagLib 2.3.2](https://taglib.org/releases/taglib-2.3.2.tar.gz) | `3ca2d8afaa7f1cf7f6ed10e511ebc368bfacd6dcaa3dbfa690b89e502e8963dc` | Ninja 149/149，libtag.so.2.3.2（ELF64 AArch64） |
| [FFmpeg 8.1.4](https://ffmpeg.org/releases/ffmpeg-8.1.4.tar.xz) | `8155bdaf6640bfcec206d543a152832d1737a225eb64edf7d9e4f912f0f04bac` | libavformat.so.62、libavcodec.so.62、libavutil.so.60、libswresample.so.6，ELF64 AArch64，未打包或调用 |

在干净的宿主构建目录解压后，使用套件的 CMake 和 Ninja。`file`、`llvm-readelf -d` 核对 ELF 架构和动态依赖。FFmpeg 上游没有独立的 ohos configure 分支，本次使用其 linux 构建分支配合华为的目标编译器和 sysroot。此举只能说明所选源文件可交叉构建，尚需处理 SONAME、加载、权限、音频和分发合规。

```bash
common=(-G Ninja -DCMAKE_TOOLCHAIN_FILE="$SDK/native/build/cmake/ohos.toolchain.cmake"
  -DOHOS_ARCH=arm64-v8a -DOHOS_PLATFORM=OHOS -DOHOS_SDK_NATIVE="$SDK/native"
  -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF)
cmake -S flac-1.5.0 -B ohosflac "${common[@]}" -DBUILD_CXXLIBS=OFF -DBUILD_EXAMPLES=OFF \
  -DBUILD_DOCS=OFF -DBUILD_PROGRAMS=OFF -DWITH_OGG=OFF -DCMAKE_POSITION_INDEPENDENT_CODE=ON
cmake --build ohosflac --target FLAC -j 5
cmake -S taglib-2.3.2 -B ohos-tag "${common[@]}" -DBUILD_SHARED_LIBS=ON -DBUILD_BINDINGS=OFF \
  -Dutf8cpp_INCLUDE_DIR="$PWD/taglib-2.3.2/3rdparty/utfcpp/source"
cmake --build ohos-tag --target tag -j 5
cd ffmpeg-8.1.4
bin="$SDK/native/llvm/bin"
./configure \
  --enable-cross-compile \
  --target-os=linux \
  --arch=aarch64 \
  --cc="$bin/aarch64-unknown-linux-ohos-clang" \
  --cxx="$bin/aarch64-unknown-linux-ohos-clang++" \
  --ar="$bin/llvm-ar" \
  --ranlib="$bin/llvm-ranlib" \
  --nm="$bin/llvm-nm" \
  --strip="$bin/llvm-strip" \
  --sysroot="$SDK/native/sysroot" \
  --disable-autodetect \
  --disable-network \
  --disable-programs \
  --disable-doc \
  --disable-debug \
  --disable-everything \
  --disable-avdevice \
  --disable-avfilter \
  --disable-swscale \
  --disable-asm \
  --disable-symver \
  --enable-pic \
  --enable-shared \
  --disable-static \
  --enable-demuxer=wav,flac,mp3,mov,aac \
  --enable-decoder=pcm_s16le,pcm_s24le,pcm_s32le,flac,aac,alac,mp3float \
  --enable-encoder=pcm_s16le,pcm_s24le,flac,aac,alac \
  --enable-muxer=wav,flac,ipod \
  --enable-parser=aac,mpegaudio,flac \
  --enable-protocol=file
make -j 5
```

FFmpeg 的 configure 输出列出 AAC、ALAC、FLAC、mp3float、pcm_s16le/s24le/s32le 解码器，AAC、ALAC、FLAC、pcm_s16le/s24le 编码器，只启用 file 协议，显示 LGPL 2.1 or later。该清单与系统 AVCodec 支持表分开统计。
