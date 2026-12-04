# Music 工作台 v0.2.2

- Windows 与 Mac 移植预览采用 Apple Music 风格的原生 Tk 桌面界面。侧栏可切换发现、音乐库、标签与歌词、下载队列、本地转码和设置六个页面。
- Windows 在创建窗口前启用 Per-Monitor V2 DPI 感知。控件间距和尺寸通过 `px()` 换算，字体使用 `tk scaling`，窗口大小限制在显示器工作区内。封面请求至少 600 × 600 像素的源图，再由 FFmpeg 用 Lanczos 滤镜重采样到显示尺寸。
- 设置页「解密服务自动化」复选框及其容器使用与卡片一致的 `#f7f7fa` 背景，并缩小垂直间距。

## Windows 安装识别与登录凭据

安装程序会识别目标目录：新目录为全新安装（fresh）；旧版、同版本或含 MusicWorkbench.exe 的无版本标记便携目录执行更新（update）；检测到更高版本时为降级（downgrade），交互安装会要求确认。

Windows 设置中的「本地加密保存解密服务登录信息」（remember_service_credentials）默认开启。登录信息由当前 Windows 用户的 DPAPI 加密，更新会保留 service-runtime/account-cred.json。若安装目录中的副本丢失，工作台可从同一用户的 %LOCALAPPDATA%\MusicWorkbench\account-cred.json 恢复。需要移除两份凭据时，可运行 service-tools\ServiceManager.exe --clear-credentials。
