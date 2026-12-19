# 按来源查可用歌曲与 HTTPS 断点续传

2026-12-19 UTC。官方 HarmonyOS PC 模拟器、独立 openEuler ARM64 虚拟机及合成 WAV。没有使用真实登录、私人音频或 Apple 下载器。开发机仍用 [HDC 和虚拟套接字转接](amdl.md)，未在华为 PC 融合开发引擎上复测。

## 结果

| 项目 | 实际观察 |
| --- | --- |
| 检索 | HTTPS 文件源有 5 条合成记录。`--probe-origin` 启动时逐一核对首字节和总长度，略过 HTTP 403 与 404 各 1 条。两代 HAP 均只看到剩下的 3 条。首字节能读不代表全曲内容正确 |
| 中途失败 | 每次独立运行在第一首歌的第 524288 字节偏移处返回一次 HTTP 503。[已收到的两段保留](screenshots/origin20-interrupt.png)，后面的歌曲照常处理。点击单曲重试，文件源观察到从 524288 续取，每轮只有 1 次从 0 开始的正文请求 |
| 暂停 | API 20 在[整体进度 20%](screenshots/origin20-pause.png)、API 26 在 18% 暂停，继续后均完成。传输占总任务的 70%，其余包括校验和保存 |
| 内容不符 | 第二首回复正确长度但 SHA-256 与清单不同。两台均报告失败且未保存错误音频。API 26 测得取消后[不再显示重试文字](screenshots/origin26-clean.png) |
| 结果 | 最后一首一次成功。每台最终各得[两首](screenshots/origin20-resume.png)。通过 HDC 取回完整目标树复核，只有以下两个 WAV，未发现其他文件或暂存残留 |

两份成品均在 `合成音源/分段验证/` 下。采样率 44100 Hz、16 位、立体声。两台设备逐文件 SHA-256 与各自来源相符。

| 文件 | 时长 | 字节 | SHA-256 |
| --- | ---: | ---: | --- |
| 跨段续传 #1 & 100%.wav | 40 s | 7056044 | `55f2d9a27472947b59506ebb15151fede27c69ac02beb74a62603a01535e0697` |
| 完整音频.wav | 4 s | 705644 | `ee5a4b7dcc243165eee03a0d10d7732e73fedec466d29356f3b1f801ad6f65cb` |

## 复现与版本

使用 [Go 文件源](../../harmonyos/tests/https_origin.go) 和[服务](../../harmonyos/service/README.md)。两者分别监听本机回环。仅在隔离的临时环境里运行以下命令，参数 `T` 指向尚未创建的私有目录。文件源会自行生成合成数据和临时访问资料，最多运行 2 小时。不要归档这个目录。仅为测试进程指定证书，不安装系统证书。

```sh
cd harmonyos
T="$(mktemp -d)/fixture"
go run tests/https_origin.go "$T" &
# 等待文件源创建 "$T/ready" 后再启动已构建的服务
SSL_CERT_FILE="$T/test.pem" ./mwb-amdl-linux-arm64 \
  --catalog "$T/catalog.json" --origin "$(cat "$T/address")" \
  --origin-token-file "$T/access" --probe-origin --public "$T/link.json"
```

按[服务说明](../../harmonyos/service/README.md)完成配对，选择三首原文件，指定新的空目录。等待后两项结束，再重试首项、暂停及继续。最后取消内容不符的失败项。关闭服务后清理自己的测试目录。

| PC 镜像 | 未签名 release HAP SHA-256 | Linux ARM64 服务 SHA-256 |
| --- | --- | --- |
| 6.0.0.48 · API 20 | `493fe5098ea2f3e1c5ce9c011898e44d83d658397f6e117dd844d19a719df02a` | `8dffa23bbd1aa14a4aac3166bbcfc3714590e58854548023c247830aca4d2d14` |
| 7.0.0.107 · API 26 | `b945c62670b0338a24e35620121916b28916ff3ffae61a247388d761cfbd9743` | `a4d51cdbaa2c6572cb47e8eb538053c03d0e30559f41a4dd7b1673ff4997f545` |

API 20 使用前一轮 HAP 和未增加启动检查摘要的服务，API 26 使用含取消提示修复和[更新检查](updates.md)的构建。Go 1.27.5 宿主 `go vet` 与启用竞态检查的 18 个一级测试、openEuler ARM64 进程测试通过。覆盖从正式版报告离线生成远程清单、对象名转义、错误的 206、无可用文件、故障重试、撤回和分段校验。网络故障时不会将全库显示成无结果。当前续传范围为同一次会话。
