# 重建历史 Windows 服务文件系统

本配方用于核对或维护 Windows 便携版中的 `service/clean-rootfs.tar.gz`。它从两个公开发行文件重组 tar 归档，全程只读输入，运行时无需 WSL 或管理员权限。当前 Windows 打包流程直接从固定 SHA-256 的 v0.2.0 便携 ZIP 取用已发布服务文件。[Windows 打包说明](../windows/README.md) · [v0.2.0 发行页](https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/v0.2.0)

| 输入文件 | SHA-256 | 上游 |
| --- | --- | --- |
| `ubuntu-base-22.04.5-base-amd64.tar.gz` | `242cd8898b33ea806ef5f13b1076ed7c76f9f989d18384452f7166692438ff1a` | [Ubuntu Base 22.04](https://cdimage.ubuntu.com/ubuntu-base/releases/22.04/release/) |
| `Wrapper.x86_64.latest.zip` | `4bf5ec7869c57baeab13832d14b5c8d1c1167a6dd492a837f1d9b8fb42c2d67a` | [WorldObservationLog/wrapper 发布页](https://github.com/WorldObservationLog/wrapper/releases/tag/wrapper.x86_64.latest) |

上游的 `latest` 标签可重新指向其他文件。脚本会拒绝与表中摘要不符的副本。需要原始成品时，可直接从 v0.2.0 便携 ZIP 提取 `MusicWorkbench/service/clean-rootfs.tar.gz`。

在仓库根目录打开 PowerShell，将上述输入文件放在 `inputs` 下，运行以下命令。输出目录的父目录须已存在，输出目录本身必须是新目录。

```powershell
py -3.14 packaging/legacy-rootfs/build_rootfs.py --ubuntu inputs/ubuntu-base-22.04.5-base-amd64.tar.gz --wrapper inputs/Wrapper.x86_64.latest.zip --output rootfs-rebuilt
```

归档按原顺序写入 Ubuntu 成员，保留元数据并跳过随基础镜像提供的网络与 WSL 配置。随后按 ZIP 顺序写入 wrapper 文件、目录和符号链接，最后补入 `root/rootfs/dev` 和 `etc/wsl.conf`。脚本在创建输出前校验两项输入，完成后校验完整的未压缩 tar。

## 实测基线

Windows x64、CPython 3.14.7 上隔离重建，与历史归档解压后的完整 tar 流逐项核对如下。v0.2.0 便携 ZIP 中原件的 gzip 文件 SHA-256 为 `85714f8bc41ab1488d28f984ca441b7337ef063f8d996a36e45ad34fd37a6bfd`。重新压缩时 gzip 头含构建时间，比较新旧结果应使用下表的 tar 摘要。

| 项目 | 原始归档与本次重建 |
| --- | --- |
| 未压缩 tar 字节数 | 205,445,120 |
| tar 成员数 | 3,614 |
| 未压缩 tar SHA-256 | `76565462f40f42407eeb30de0d20d84acbfae41f310357b0cb27372b42848ac4` |

负例验收确认任一输入损坏都会在写入前报错，已有输出目录中的文件得到保留，模拟写盘异常会清理本次新建的部分归档和目录。WSL 导入和服务登录属于独立的运行时验收。
