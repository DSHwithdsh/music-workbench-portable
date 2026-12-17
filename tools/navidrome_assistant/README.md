# MusicWorkbench 可选服务器助手 1.0.0

供拥有服务器管理权限的用户在服务端单独安装。仅浏览、搜索、管理歌单，以及使用本机目录、SMB 或 SFTP 时均可跳过。工作台部署的本机服务器已经具备独立的备份和升级入口，无需此助手。

## 在 Windows 服务器上准备

使用普通 Windows 用户，解压到独立目录。在该目录中打开 PowerShell。不要以管理员运行。确认 Navidrome 的曲库编号和对应的真实文件夹，在工作台「扩展中心 → 连接信息」核对编号。请把示例路径与编号换成自己的。默认状态目录是当前用户主目录下的 `.mw-navidrome-assistant`。

```powershell
.\mw-nd-assistant.exe --version
.\mw-nd-assistant.exe init --music "D:\Music\FLAC" --library 1
.\mw-nd-assistant.exe invite
.\mw-nd-assistant.exe serve
```

1. 首次初始化仅允许查看容量与审计摘要。初始化成功后再次启动只需运行 `serve`。可在另一个终端运行 `invite`。配对码五分钟内有效，最多尝试五次，成功后立即作废。
2. 默认只监听回环地址 127.0.0.1 的 8453 端口。如需局域网，在受信任的私有网络上改用 `serve --listen 192.168.1.20 --port 8453`，换成这台服务器实际使用的私网 IPv4。助手不会配置路由、防火墙、开机启动或后台服务。请勿对公网开放。
3. 在工作台中打开对应连接的助手页，填入同一主机的 HTTPS 地址（例如 `https://192.168.1.20:8453`）、设备昵称、指纹和配对码。通过可信通道核对服务器显示的完整 SHA-256 指纹。请勿分享配对码、设备文件或整个状态目录。
4. 终端按 Ctrl+C 结束助手。Navidrome 的服务状态独立。关闭工作台后不会驻留托盘进程。

## 按需授权

在首次初始化时加入需要的参数。以下示例允许发送新 FLAC 并查看脱敏日志。各路径必须存在，日志须在音乐目录外。

```powershell
.\mw-nd-assistant.exe init --music "D:\Music\FLAC" --library 1 --allow upload --allow logs --log "D:\ND\data\navidrome.log"
```

- `--allow upload` 需要曲库可写。接收程序按块和按整文件检查 SHA-256。文件发布要求支持硬链接的文件系统，例如 NTFS。同名文件、路径越界、链接与不支持的文件系统都会被拦截。
- `--allow logs --log 文件路径` 只返回已识别的时间、级别和类别，最多 50 条。
- `--allow backup --binary 服务端程序路径 --config 配置路径` 调用选定 Navidrome 的备份命令，并校验只读快照。程序摘要变化后会拒绝备份。需要本来就有数据库访问权的普通用户。配置可能包含秘密，备份仅保存在助手私有目录。
- `--allow restart` 仅可请求重启 Windows 的 Navidrome 服务。运行账号必须已有相应权限。默认 Windows 普通用户通常没有此权限。请勿为此授予管理员权限。
- 助手不接受任意命令，不能更新服务端、接管容器或访问 Docker 控制套接字。更换权限、实例或库编号时请停止旧进程，使用单独的新状态目录重新初始化并配对。`--state 路径` 放在子命令前，所有命令使用同一目录。

## 撤销和维护

```powershell
.\mw-nd-assistant.exe devices
.\mw-nd-assistant.exe audit
.\mw-nd-assistant.exe revoke <完整设备编号>
```

先将占位符替换为 devices 显示的 64 位十六进制编号。也可在工作台中撤销配对。仅清除客户端记录不等于服务端撤销。审计记录包含操作、结果和设备编号前缀，经 HMAC 链校验。能读取并修改整个私有目录的用户仍能改写记录。服务端证书和签发证书有效期为五年，设备证书为一年，过期后需更新配对。

助手可独立替换。先停止进程，备份整个状态目录到受保护的位置，保留旧程序。新版本解压到新文件夹，使用同一状态目录启动并核对容量与审计。若新版本不兼容，先停止它，再使用旧程序和升级前的状态副本。恢复旧授权记录可能使之前撤销的设备恢复访问，重新核对后才允许联网。卸载只需结束进程并移走程序文件夹，另行保管备份和授权记录。

源码运行可用 Python 3.14 和本目录 requirements.txt，命令中的可执行文件改为 `python server.py` 即可。打包脚本位于仓库的 packaging/windows/build_assistant.py。
