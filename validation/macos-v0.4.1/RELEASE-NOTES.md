# Music 工作台 v0.4.1

## Apple Silicon Mac

- 在「扩展中心」可以连接已有的 Navidrome，也可以在这台 Mac 上安装服务器。现在能管理歌单、收藏和评分，查看曲库统计。
- 本机文件夹、Finder 挂载的共享目录和 SFTP 都能双向同步。先预览再确认，默认只报告删除，遇到冲突会保留文件。
- 更新 Navidrome 组件后，重新点「启用」即可继续使用原来的连接和队列。暂停中的歌曲会继续等待。
- 修复了服务器助手在部分新版 macOS 上无法启动、部分 exFAT 外置盘收不到 FLAC 的问题。已有同名文件会保留。

## 下载哪一个

**只用工作台，下载 [Apple Silicon 安装包（DMG）](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.1%2Bmacos/MusicWorkbench-0.4.1-arm64.dmg) 即可。** 打开镜像，把应用拖到「应用程序」或外置盘的可写文件夹。

| 想做什么 | 需要的文件 |
| --- | --- |
| 使用 Navidrome | 在「扩展中心」下载，或选择 [扩展 1.1.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.1%2Bmacos/mw-ext-navidrome-1.1.0-macos-arm64.zip)，无需解压 |
| 让服务器按授权接收 FLAC、备份或重启 | 在运行服务器的 Apple Silicon Mac 上解压 [服务器助手 1.0.0](https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.1%2Bmacos/mw-nd-assistant-1.0.0-macos-arm64.zip)，按[配对说明](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/tools/navidrome_assistant/README.md)操作。日常连接曲库无需安装助手 |

## 升级提醒

- 从 0.4.0 升级，打开「设置 → 软件更新 → 检查更新」。应用装在外置盘时，请保持连接并留足下载和备份空间。
- 扩展更新后请重新启用。如果显示「授权钥匙串」，请先核对应用来源。授权前自动入库会暂停，原连接、队列和本地音乐保留。
- 新装服务器后先在本机创建管理员。默认只允许本机连接，HTTP 未加密，只在可信网络开放。退出工作台不会关闭已部署的服务，拔出曲库所在的外置盘前请先停止服务。
- 主程序和助手使用本地签名，未经 Apple 公证。每个下载文件都附有同名的 `.sha256` 校验文件。[查看安装与校验步骤](https://github.com/DSHwithdsh/music-workbench-portable/blob/964782ae665806cb0dba174110fcabdf634b3483/macos-v0.3/Mac安装说明.txt)
