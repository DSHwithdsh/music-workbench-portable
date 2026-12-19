# ALAC 双向验证

2026-12-19。PC API 26，ARM64 2in1 模拟器。调试 HAP SHA-256 为 `b754ff058e4522fbc14a3d6ea4f44a7ec8a85789d240109bc3f2502ee7be6e99`，6,212,282 字节。FFmpeg 8.1.4 四个共享库随包，设置页读到运行时版本，实际执行了编解码。依赖与选项见[本地媒体组件](../../harmonyos/docs/media.md)。[早期交叉编译探针](toolchain.md)的库未用于打包。

## API 26 模拟器

从系统文件选择器选取合成目录。转码预设 ALAC 对五首音频筛出 WAV 一首和 FLAC 两首，排除有损 AAC 和已有 ALAC。取回三个 M4A，分别通过 macOS Core Audio 的 `afconvert -f WAVE -d LEI16` 或 `LEI24` 与 FFmpeg 独立解码。对源与结果按相同精度转为小端交错 PCM 后计算 SHA-256。

| 合成输入 | M4A 字节 | 两套解码结果均与原件相同的 PCM SHA-256 |
| --- | ---: | --- |
| 晨光 WAV，30 s，双声道 44.1 kHz / 16 位 | 812498 | `9b3052e314bdb1b2fee6400a8aafdac02570bdeb7f4d14048749c222c0703474` |
| 潮汐 FLAC，24 s，双声道 48 kHz / 16 位 | 682374 | `5793a444a5fc8563fd8f8b9b52881768acafa58e22e2c771f52cb96574f79f90` |
| 蓝色时刻 FLAC，16 s，双声道 96 kHz / 24 位 | 3785389 | `e8433974468a5f081603e4fc6a383a7cd5ca30f411c69e87172c9371f87b980e` |

三份模拟器 M4A 与宿主驱动分别生成的 M4A 逐字节相等。后两份重读到封面，潮汐的两位艺术家均保留。模拟器再将独立生成的「远山」ALAC 转成 WAV 与 FLAC，原件及两份成品的 s16le 摘要同为 `c0b17ac786a5d7550ccddc71e1b329bf5d31eada7fb0c1bf763ac8cf7f3372ca`。

## 宿主

`tools/test.sh` 覆盖 6 种单 / 双声道、8–192 kHz、16 / 24 位输入，非整帧末尾。经 ALAC → WAV、ALAC → FLAC → WAV、再转 ALAC → WAV 共 18 次相等检查。拒绝 8 / 32 位 ALAC 请求、损坏输入，检查多值、内嵌歌词与 PNG 字节。宿主测试驱动、音频核心、libFLAC 和 TagLib 启用 ASan / UBSan 后通过，独立 make 编译的 FFmpeg 自身未加检测器。真机播放、签名及硬件性能未验。
