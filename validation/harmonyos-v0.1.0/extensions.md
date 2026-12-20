# Navidrome 独立安装与移除

2026-12-20 UTC。仅在官方 2in1 模拟器、合成音频及本地临时服务验证。构建、模拟器和测试数据在 RC20。开发包未签名，没有上架、未创建发行版。未使用华为 PC 真机。

两台模拟器均已确认应用市场首次使用提示，详见[最新复测和开发包摘要](extension-simulator.md)。另见[首次在线安装测试](extension-release.md)。下方保留独立装卸的初次实测。

## 使用方式

主程序只有一份。默认安装 `entry-default.hap`，下载、转码和库统计可以独立使用。Navidrome 是可选的服务器客户端。两类 HSP 由[同一份 ArkTS 代码](../../harmonyos/navidrome/)生成，选择一种即可。

| 文件 | 由谁管理 | 本轮实测 |
| --- | --- | --- |
| `navidrome-default.hsp` | 与主程序同包名的系统分包，`deliveryWithInstall=false`。开发时用 HDC，正式分发可申请应用市场按需分发 | API 20、26 均可在主程序已启动后加装，刷新后载入。正常退出后可以只移除分包。应用市场下载尚未验证 |
| `mwbnavlocal.hsp` | 鸿蒙 7 自分发插件，独立包名，适用系统和权限均符合条件时由「扩展中心」发起安装和卸载 | 已验证选文件、HTTPS 下载、取消、拒绝不匹配文件和向系统请求安装。模拟器系统服务未完成安装，尚不能声称应用内装卸成功 |

操作命令见[开发指南](../../harmonyos/README.md#独立安装-navidrome)。选择「打开扩展」后才导入客户端。开关用于停用和断开。要删除已保存的连接，应在卸载前进入扩展，断开后确认「移除连接」。不能把停用、移除连接和卸载视为同一步。

## 主程序与系统分包

使用 DevEco Studio 26.0.0.865、SDK 26.0.0.105、目标 API 26、最低 API 20、ARM64。执行 `MWB_BUILD_MODE=app bash tools/build.sh --offline`，核对 APP 内 HAP 与 HSP。内嵌组件的 `pack.info` 为完整分发清单，独立构建可只列本模块，其余成员逐个按内容比较。下表为本轮测试用的未签名 release 产物。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| APP | 2257355 | `9f46ffeb36152b05c7509cf6476dd4591b0dd7c27560a718a3beaa401a5cad01` |
| APP 中的 entry HAP | 4979299 | `5fd582237481c67de5116f3efbb754bda83b3a9f0fa7f9675cc69eadbd3a019c` |
| APP 中的 navidrome HSP | 104730 | `a29e2f0eef482496b89e6f49e026200385c0826205c3496bfd83a095f4560944` |
| 另行编译的 mwbnavlocal HSP | 105050 | `94c1db977a2c88e6a372253620f43318f396a6a890043536ff750e58c6dc5799` |

1. [检查工具](../../harmonyos/tools/check_hap.py)对照模块类型、是否随包安装、调试模式、动态库、权限及包内容。主程序没有嵌套扩展，七个客户端协议标记仅在 HSP 出现。混入调试插件或带实验信任的 HSP，检查均失败。
2. HarmonyOS 6.0.0.48 API 20 和 7.0.0.107 API 26 分别仅装上述 entry。扩展中心显示「未安装」。API 20 隐藏鸿蒙 7 安装接口。关闭端口转发，直接在「下载与任务」粘贴公开样例清单，成功[下载、转码并入库三个文件](direct.md)。两次均使用系统证书。
3. 在主程序运行时，用 [navidrome_module.py](../../harmonyos/tools/navidrome_module.py) 添加同版本分包，刷新后打开，[启用 Navidrome](screenshots/release20-module.png)，再停用、返回。两次均保留当前三首曲目。API 20 额外验证拒绝传入另一类 HSP，工作台运行中移除命令也被拒绝。
4. 关闭窗口并确认进程已退出。工具检查设备是否支持 [bm 单模块卸载](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/bm-tool/)，只执行 `bm uninstall -n io.github.dshwithdsh.musicworkbench -m navidrome`。再次检查 entry 存在、分包消失。重新启动后[显示未安装](screenshots/release26-after.png)，仍可打开下载入口，导出目录中均保留 WAV、FLAC 和 M4A。API 20 卸载后对三个文件再次逐一核对 SHA-256，完全相同。没有把内存里的临时队列当成跨启动持久化功能。

[动态依赖](https://developer.huawei.com/consumer/cn/doc/harmonyos-center-guides/faqs-compiling-and-building-48-0000001967714009)很重要。早期静态依赖试验中，仅安装主包返回 `9568305`。独立探针还观察到，直接导入缺失的 HSP 可能结束进程。当前实现先查系统模块清单，在用户明确打开时再次确认，再动态导入并加载 ArkUI 组件。

## 应用内安装的验证边界

- [应用市场按需分发](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/store-moduleinstall-arkts)与 [moduleInstallManager](https://developer.huawei.com/consumer/cn/doc/harmonyos-references/store-moduleinstallmanager) 负责同应用分包。普通安装来源不会显示市场入口。单独调试实验将分包放入指定测试缓存，市场服务返回未同意基础声明。没有代替用户同意协议。正式上架与实际下载、取消和更新均待验。
- [自分发插件接口](https://developer.huawei.com/consumer/cn/doc/harmonyOS-references/js-apis-pluginbundlemanager/)自 API 26 提供。按[受限权限说明](https://developer.huawei.com/consumer/en/doc/doccenter-capabilities/restricted-permissions/)在主程序声明 `ohos.permission.kernel.SUPPORT_LOCAL_PLUGIN`。本地安装可声明使用，上架需另核申请条件。运行时先检查版本和权限，再枚举插件。API 26 模拟器权限检查已通过。
- [本机安装器](../../harmonyos/entry/src/main/ets/optional/LocalPlugin.ets)只接收与主程序同一批构建的插件。用户指定的单文件 HTTPS 地址不接受账号、查询、片段或跳转。上限 2 MiB，下载完成和暂存后分别核对长度与固化的 SHA-256。安装完成后重新查系统状态，校验包名、模块、版本与本机安装记录。不保留来源地址。卸载需再次确认。
- 用普通 debug HAP `ac2171424f1f5ab20a127b9b058fce6e85559c5e27b7cf098eb02f19ce4dedda` 测试文件选择，选错类型或修改一个字节均未安装。配套文件通过校验，系统返回 [17700101 包管理服务异常](https://developer.huawei.com/consumer/cn/doc/harmonyos-references/errorcode-bundle/)。该次模拟器的系统日志在外部插件检查处明确报告 `SECURITY_PRIVACY_SERVER_ENABLE is disabled`。该现象仅针对这次镜像，不能据此推断所有真机均不支持，也不能推断签名校验已过。未修改系统安全配置。
- API 26 临时实验环境通过 HDC 回环转发下载 242641 字节的配套 HSP。修改内容被拒绝，302 未访问跳转目标，延迟请求可取消，原始内容交给系统后同样收到 `17700101`。需要在具备该服务的鸿蒙 PC 上使用匹配的正式或开发身份复测安装、打开、退出、重启、卸载和重装。

## 客户端复测

继[首轮连接实测](navidrome.md)后，在单独的测试副本中仅为指定回环服务配置信任，使用测试版主程序与同包分包。官方 Navidrome 0.65.0 服务在宿主运行，经 HDC 转发，使用临时用户、合成 FLAC 和合成歌单。两台模拟器均完成连接、系统保险箱保存、[查看歌单和重复加入提示](screenshots/split26lab-playlist.png)、收藏、五星评分、离开后手动重连及恢复只读。独立读回服务端，歌单保持两首，收藏和五星均生效。两端都清除测试评分与收藏、移除保存连接、停用、重启并确认不再显示已存连接。测试副本不作为交付物，未修改系统信任。

实验主程序 SHA-256 为 `ce05603f45fdcc98e02fa647583894aefbc17349b9d440638e5727eb9e959c16`，同应用分包为 `9b8967d0fd5eb26727547de6ea37b18504cded9fd954969a1b81c360bf699f9b`，独立实验插件为 `c71ac31e2e9f46f69b92bfe2263666d509625a23895a5a3cdaf9bd9df31cf555`。未使用个人曲库、真实凭据或公开安装包。
