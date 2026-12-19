# 最低兼容系统实测

2026-12-19，官方 HarmonyOS 6.0.0.48（SP31DEVC00E47R1P3）2in1 模拟器，MateBook Pro 屏幕规格 3120 × 2080、304 dpi，4 GiB RAM。设备属性为 emulator、20、arm64-v8a。宿主和 SDK 同[工具链](toolchain.md)，与 API 26 分开启动。未使用真机、私人音乐或账户。

## 安装与默认库

- 系统首次初始化且处于锁屏时，安装报 304、启动报 10106102。进入模拟器默认测试用户桌面后，`hdc install -r` 与 `aa start` 成功。`bm dump` 在系统应用卷的 `/data/app/el1/bundle/public/io.github.dshwithdsh.musicworkbench` 找到代码。没有改动系统权限、签名或默认安装盘。
- [首次启动](screenshots/api20-first-start.png)显示七个入口。通过系统选择器选中合成的 MWB-Audio，[决定设为默认](screenshots/api20-default.png)。扫描 5 首，UTF-8、空格、井号、与号、百分号路径正常。关窗后进程退出。重新打开，仍能读取 5 首、恢复独立输出目录、关闭的更新说明没有重现。小艺输入法网络及联系人等授权未同意。
- [FLAC 播放](screenshots/api20-playback.png)后暂停位置约 2430 ms。点击进度条后出现定位到 14 秒的回调，恢复再暂停。[元数据页](screenshots/api20-tags.png)显示两位艺人、专辑和原有封面。其他试听中 WAV、AAC 及 96 kHz / 24 位 FLAC 的进度均推进。ALAC 直放返回[系统错误 5400106](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-references/errorcode-media/)，应用的本地解码仍能无损转出 WAV。

## 目录操作差异及修复

早期 HAP `8e8ce87f6788353534cfeb512eeef806d3596ee3a74347c72934e5be65439c60` 在 API 26 能写入，API 20 清理零字节的兼容性探针失败，任务进入待重新授权。隔离诊断包确认，无论测试工具创建还是系统选择器新建的子目录，`renameat2(RENAME_NOREPLACE)` 返回 22，文件打开和关闭后的 `unlinkat` 都返回 13，按绝对路径删除也失败。使用系统 `fs.unlink` 对本次创建的零字节文件返回 13900012。测试专用空文件已核对后清理，诊断逻辑没有纳入交付包。

[官方 fileShare](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-references/js-apis-fileshare/)说明父目录有写权限时，创建、删除、重命名通常无须单独授权。这里只记录实际镜像差异，没有扩大申请权限。移除用户目录探针后，按 [输出保护方案](storage.md) 从已验证的内置暂存结果独占写入。修正后 HAP SHA-256 为 `224388d83424ff293cda0356f271ebeecf596b7061839f7744129f12da1ec09d`。

## 编码和独立校验

[两项 FLAC 转码](screenshots/api20-result.png)遇到同名输出均写入 `(2)` 副本。前一份及新产物字节相同，独立 FFmpeg 解码为 s16le 与原始 PCM 完全相同。

| 来源 | 帧数 | 结果字节 | 解码 PCM SHA-256 |
| --- | ---: | ---: | --- |
| 44.1 kHz、16 位、立体声 WAV | 1,323,000 | 756,542 | `9b3052e314bdb1b2fee6400a8aafdac02570bdeb7f4d14048749c222c0703474` |
| 44.1 kHz、16 位、立体声 ALAC | 529,200 | 306,835 | `c0b17ac786a5d7550ccddc71e1b329bf5d31eada7fb0c1bf763ac8cf7f3372ca` |

- 另外 3 个 WAV 和 3 个 ALAC 全部与来源解码后的 s32le 字节一致，覆盖 44.1、48 和 96 kHz。3 个 MP3 320 均通过首尾信号校验。
- 此轮 API 20 系统 M4A 封装的 3 个 AAC 256 任务在界面报告成功。取回独立解码后，两个 44.1 kHz 通过，48 kHz“潮汐”扣除 1024 帧延迟后少 1024 帧。该轮结果判为未通过，不将任务返回成功等同于音频验收。详见[编码记录](system-codecs.md)。

## ALAC 试听与音乐库切换复测

初版走系统播放器时，还遇到过准备调用先于格式错误回调而失败。按照[华为音频格式表](https://developer.huawei.com/consumer/cn/doc/harmonyOS-guides/avcodec-support-formats/)中的 ALAC 解码起始版本，API 20 和 21 对支持的 ALAC 主动使用[本地解码路径](alac.md)。API 21 仅做源码检查。

在 API 20 上，HAP `bcbbb0af193f104b19bb6a00f3052c6e2ea98b4ea8bf73e607d417ac46bdbaf2` 测试结果如下。

1. [远山试听](screenshots/api20-alac.png)播放后暂停、定位至 9 秒、继续并抵达 12 秒结尾。ALAC → FLAC → ALAC 切换及停止成功。进度和事件由 ArkUI 及播放器回调确认，未测声卡输出。
2. ALAC 试听推进到 1086 ms 时，在测试用户的 Download 目录临时移走 MWB-Audio。5.6 秒后检查，出现[断开提示](screenshots/api20-disconnected.png)，进度归零，停止试听。分别在原路径缺失、原路径存在同名空文件夹时点击重新连接，均拒绝。放回原测试目录后重新连接，读回 5 首。
3. 关闭窗口，移走合成目录，离线启动出现提示。另选 MWB-Edges，应用[询问是否设为默认](screenshots/api20-alternate.png)。选「仅本次使用」后显示 4 首。设置页仍显示默认 MWB-Audio。放回该目录，退出重开恢复 5 首。这里模拟了路径失效，没有连接物理外置盘。
