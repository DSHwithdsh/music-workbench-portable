# 窗口、后台与可移动音乐库核查

2026-12-19，官方 PC 2in1 商用 SDK 26.0.0.105，最低兼容 6.0.0（API 20）。以下结论来自华为公开接口、已安装的 SDK 声明及[模拟器实验](../../validation/harmonyos-v0.1.0/storage.md)。面向本地音频工作台，不把视频导出示例、OpenHarmony 设备或其他 OS 的行为作为 PC 实测。

## 最小化、系统后台和退出

| 情况 | 证据及实现 |
| --- | --- |
| 标题栏最小化 | [PC 应用退出](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-guides/app-stop-for-2in1/)区分窗口不可见与 UIAbility 生命周期。工程只声明 2in1。分别监听 WindowStage 的 SHOWN / HIDDEN 和 UIAbility 的前后台事件，不用最小化事件终止队列。具体测试记录不能推成锁屏或长期运行保证 |
| 正常关窗 | 使用 PREPARE_APP_TERMINATE 和 onPrepareToTerminate。未保存草稿或队列运行时要求用户决定是否退出。确认后等待取消和清理，没有隐藏驻留服务。强制结束时不能假设会收到预关闭回调 |
| 后台任务 | [长时任务类型](https://developer.huawei.com/consumer/cn/doc/doccenter-capabilities/continuous-task/)与[接口约束](https://developer.huawei.com/consumer/cn/doc/harmonyOS-references/js-apis-resourceschedule-backgroundtaskmanager/)区分计算任务 taskKeeping 和媒体导出 specialScenarioProcessing。API 20 的 TASK_KEEPING 面向 PC，21 起 TASK_KEEPING 对 PC 无对应 ACL 要求。官方将后台媒体导出列入 API 22 引入的特殊场景，API 22–23 需要 KEEP_BACKGROUND_RUNNING_SYSTEM，24 起改为 KEEP_BACKGROUND_RUNNING_SPECIAL_SCENARIO。需要核查具体场景、用户授权、通知、暂停和撤销。计算任务接口可用不代表音频导出能免去场景审核。此包未申请后台特权或冒用播放、数据传输任务 |
| 锁屏、合盖和温控 | [RunningLock](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-references/js-apis-runninglock/)的 BACKGROUND_USER_IDLE 自 API 23 提供，不能阻止合盖等强制睡眠。本包不持此锁。强制睡眠、进程回收、任务上限、温控及 24 小时写入配额仍待物理机与审核确认。不能承诺关窗、锁屏、休眠或系统强杀以后不中断 |
| 音频恢复 | 任务以一首为边界。输入采样、编码器延迟、MP4 封装和校验都需要一致的上下文。不能直接套用视频关键帧分段后拼接到 AAC、MP3、ALAC。进程内可以暂停和恢复，重新编码从曲首开始 |

## 文件授权与介质识别

1. [选择用户文件](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/select-user-file/)提供 DocumentViewPicker。本应用按用户选择读取目录，无需遍历整个内置盘或移动盘。只有明确设为默认的音乐库才持久申请读取，输出目录另行选择并申请读写。配置只在应用内，默认库中不放置隐藏标识文件，不要求只读音乐库变为可写。
2. 依照[授权持久化](https://developer.huawei.com/consumer/en/doc/HarmonyOS-Guides/file-persistpermission/)及 [fileShare](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-references/js-apis-fileshare/)区分持久登记、在进程中激活、当前是否可读写。重启需要显式激活。外接存储拔出后保留 30 天的机制自 **26.0.1** 开始，同介质重新插入可恢复，超过 30 天的清理在后续插入介质时触发。26.0.0.105 不能据此承诺重插时的权限保留，热拔中的写入完整性不在这一承诺内。
3. 商用 SDK `@ohos.fileshare.d.ts` 声明了 READ_MODE、WRITE_MODE、PolicyErrorResult、PERMISSION_NOT_PERSISTED 等。API 26 实测存在登记、激活和读写成功但 checkPersistentPermission 返回 false 的组合。首次就未获得肯定值时界面只标记“已记住位置”，写入前需再次激活、验证实际访问及身份。曾获得肯定值后转为 false 时停写。激活错误 13900001 可按可用的策略细分原因，不能仅靠错误码判断设备已经拔出。
4. [系统公共事件](https://developer.huawei.com/consumer/cn/doc/doccenter-references/api/commoneventmanager-definitions/)中的卷挂载事件要求系统应用权限 STORAGE_MANAGER。本包不申请这项权限。前台或仍在处理音乐时每 5 秒探测已选择目录的可读性和身份，返回前台复核。文件操作还需独立处理异常。离线时通知、停止相关试听、阻止相关任务，保留默认选择并允许重连、另选、暂缓。
5. [外置卷信息 API](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-references/js-apis-file-volumemanager/)起始版本 26.0.1，当前 SDK 无此接口。当前核验完整 URI 和目录的设备号、inode（以字符串传过 Node-API）。身份改变时要求用户重新确认。不能以此识别所有物理介质，尤其是重用设备号或克隆卷。未来可在有条件的 SDK 上增加卷标识与文件系统信息比对，仍需考虑同型号克隆盘和目录重建。没有把真实硬盘序列号写入配置或日志。

## 真机验收清单

仅用合成音频、独立测试盘和测试账户。不可用日常用户盘进行破坏性试验。

- 比较 API 20、26.0.0 和有条件的 26.0.1 及更新固件。记录系统版本、设备、SDK、签名及授权模式。核验安装在系统内置存储，移除外置库后仍能启动和浏览设置。
- 在独立测试库上比较最小化、切回、锁屏、睡眠、常规关闭和强制结束。检查输出时长、音频采样、标签、未完成文件、进程释放和重新启动。分别记录电池供电、接电、热状态与峰值内存。
- 外接两块不同的测试介质。验证只读库、默认库冷启动、同盘重连、不同盘同名目录、取消选择、选择临时库和显式修改默认库。不得自动把新介质当成旧库。逐一检查输出和源位置相同、不同及跨卷时的权限、容量和剩余空间。
- 在专用测试配置中撤销访问权，分别于扫描、试听、处理、提交前后观察。记录未授权拒绝、断开提示、原件字节和输出校验。先做可逆的卸载和目录替换模拟。任何可能导致数据丢失的断电、格式化、改动系统时间或热拔试验另行安排。
