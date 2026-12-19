# 同机传输验证 · 开发者工具

这套工具验证一个具体问题。鸿蒙 PC 的原生窗口能否从同机 Linux 服务可靠接收一个文件，并始终把音乐库权限留在鸿蒙一侧？

**测试数据由程序合成。** 只接受 40 秒或 180 秒的双声道 WAV 任务。没有账号、外部网址、命令执行接口、真实音乐及 AMDL 下载器。Go 服务只绑定回环，不读音乐库。ArkUI 测试程序的包名为 `io.github.dshwithdsh.mwbcompanionlab`，只声明 `ohos.permission.INTERNET`，不会随产品安装。测试结果见[验收记录](../../../validation/harmonyos-v0.1.0/companion.md)，设计边界见[同机服务方案](../../docs/amdl-local.md)。

## 在鸿蒙 PC 上验证

目前只在独立 openEuler 虚拟机和 PC 模拟器之间使用开发机转发测过。下列真机流程**待执行**。

1. 在 DevEco Studio 打开下面生成的项目，使用与测试设备及应用身份匹配的调试签名构建安装。调试包仅面向 HarmonyOS 7.0 API 26、2in1、ARM64。随开发套件提供的未签名包只用于模拟器。
2. 关闭该端口的 HDC 反向转发、开发机代理及其他转接程序。打开[融合开发引擎](https://consumer.huawei.com/cn/support/content/zh-cn16114608/)，确认主用户、引擎版本、`uname -m` 为 `aarch64`、系统时间正确。按[华为文档](https://consumer.huawei.com/cn/support/content/zh-cn16114638/)在“设置 → 可选功能 → 启用 localhost 转发”增加 TCP 17890。记录网络模式及空闲冻结设置。
3. 将二进制复制到 Linux 自己的可执行工作目录中。在该目录以普通用户前台运行。不需要容器、root、系统服务或 Python。

   ```sh
   chmod u+x ./mwb-companion-linux-arm64
   ./mwb-companion-linux-arm64
   ```

4. 终端会显示公开 JSON 文件名、20 个十六进制字符的文件指纹和六位短时配对码。只把新生成的 JSON 通过专门的共享目录复制到鸿蒙侧。请勿共享整个音乐库或主目录。文件内只有公开 CA、叶证书公钥摘要和版本。不要安装系统证书，不要把配对码或终端截图发给他人。
5. 在“同机传输验证”中选择该文件，逐字核对显示的指纹与 Linux 终端一致，再输入当前配对码。码每 120 秒轮换，每期最多允许五次错误。每次启动只能配对一个会话。会话随 Linux 程序退出失效，程序最长运行 20 分钟。断开后要重启服务、重新选择新文件并配对。
6. 在鸿蒙侧选择专用空目录，建议预留 80 MiB 以上。先传 40 秒，再选 180 秒，分别验证暂停、继续与取消。测试 180 秒任务时有意在每段后增加 65 毫秒延时，方便暂停。回读完成并获得服务确认后才会显示“校验通过 · 服务端已确认”。
7. 记录系统与引擎版本、能否配对、字节数与校验结果。用下方脚本独立复核文件。若 VM 运行中仍无法配对，记录 HAP 错误并在 Linux 内单独确认监听情况。不能据此推断是应用权限或回环转发中的哪一层失败。勿改为监听全部网卡、使用明文或忽略证书。测试结束后 Ctrl+C 停止服务，移除本次转发规则，清理本次公开文件及合成样本。

## 构建与复核

在本目录下运行，`OUT` 指向已有的独立输出目录，`$OUT/project` 必须尚不存在，且在 `harmonyos` 工程外。已测 Go 1.27.5、DevEco Studio 26.0.0.865、SDK 26.0.0.105。Python 3 用于生成工程与离线验收，Go 端只使用标准库。

```sh
export OUT="$(mktemp -d)"
(
  cd server
  go vet ./...
  go test -count=1 ./...
  CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -trimpath -buildvcs=false -o "$OUT/mwb-companion-linux-arm64" .
)
python3 -B make_project.py "$OUT/project"
(
  cd "$OUT/project"
  ohpm install --all
  hvigorw --mode module -p module=entry@default -p product=default -p buildMode=debug assembleHap --no-daemon
)
```

在支持 Go 数据竞争检测的开发机可额外执行 `(cd server && go test -race -count=5 ./...)`。若使用 go test 交叉编译，`go test -c` 只生成测试程序，实际运行需另备 Linux ARM64 环境。

```sh
python3 -I -B verify_wav.py "$TEST_DIR"/MWB-*.wav
```

脚本按长度判断样本，检查 WAV 参数、每个左右声道采样点和完整文件 SHA-256。只传入本次生成的合成 WAV。

## 实验接口和文件边界

前缀固定为 `https://127.0.0.1:17890/api/v1`。禁止代理、缓存、重定向和跨站请求。临时 CA 与叶证书每次启动重新生成。私钥和会话令牌仅在内存中使用。服务无请求日志。TLS 只认证服务，配对需要用户核对文件指纹。

| 方法与相对路径 | 用途 |
| --- | --- |
| `GET health`、`POST pair` | 核对协议与块大小，提交短时码。在其他路径必须使用本次令牌 |
| `POST tasks` | 限定为合成 WAV，同一幂等键重复请求返回原任务。每会话最多创建 16 项，一次一个未完成任务 |
| `GET tasks/{id}`、`POST tasks/{id}/pause`、`resume`、`cancel` | 查询进度及暂停、恢复、取消。在传输前核对长度、格式及预先给定的摘要 |
| `GET tasks/{id}/artifact/download` | 需要 `If-Match` 和单个连续字节范围。每次至多 256 KiB。客户端核对 206、ETag、Content-Range、类型和实际字节数 |
| `POST tasks/{id}/artifact/ack` | 服务已顺序发送至文件尾，且收到客户端回读后的正确长度和摘要，才标记完成。重复确认安全 |

输出名只由校验过的任务 ID 生成。应用对已打开的授权目录和相对文件反复核对设备号、inode、类型和长度。暂存文件与成品均由 `openat` 独占创建，拒绝覆盖已有文件。先同步暂存并回读校验，再独占创建成品、复制、同步和第二次回读。成功确认后尝试清理暂存。若服务已完成但回包丢失，优先重验同一成品并重发确认。

目录检查是文件系统提供的尽力保护，无法替代真实热插拔和并发改名测试。复制过程不具备原子可见性。断电、强退或写入失败可能留下 `.part` 或不完整的同名成品，需在测试目录手动核对。暂停进度只在同一次前台会话内有效。故障时不会改写其他位置，也不会自动选择内置盘。
