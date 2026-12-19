# 独立同机 HTTPS 通信验证

2026-12-19，HarmonyOS 7.0.0.107 SP8、MateBook Pro 2in1 模拟器，API 26 ARM64。结果只证明 ArkTS 原生客户端经 [HDC 反向转发](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-Guides/hdc/)能与开发机上的合成服务交换数据。**没有在真实鸿蒙 PC、融合开发引擎、openEuler 或 Docker 上运行，未登录或调用 AMDL。** [原理、限制和下一轮真机计划](../../harmonyos/docs/amdl-local.md)。

## 本轮证据

- [服务与生成器](../../harmonyos/tests/pc_service_probe.py)只绑定 `127.0.0.1:38471`。服务基于 macOS 宿主的 Python 标准库和临时 TLS 证书。固定健康检查和只读合成音频两个路径，默认 300 秒后停止。没有接受用户文件路径、跳转目标、账号、指令或任意网络地址的入口。
- [独立 ArkTS 验证端](../../harmonyos/tests/loopback_probe/Index.ets)使用 [Network Kit](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-references/js-apis-http/)，单独声明 INTERNET，禁用代理、缓存和重定向。限制读取字节，只有点击时请求固定回环端点。证书验证启用，仅为本测试请求补充临时 CA 的公开证书，系统信任库不变。无磁盘落盘和生产账号认证。为禁用重定向，测试应用要求 API 23 以上。
- 测试包名 `io.github.dshwithdsh.mwbloopbacktest`，最终实验包 SHA-256 为 `26ed7485fe831964009b1b9bc8d3ca67eaf5fec1e0c51251d1d5ca89b4e5aad3`。该包及密钥材料均不作为交付物。工作台 HAP 不包含此测试代码和网络权限。实验完成后卸载测试应用、删除本次转发和临时密钥，确认 `hdc fport ls` 为空。

| 场景 | 模拟器及服务观察 |
| --- | --- |
| 无服务、无转发 | 网络库错误 2300007 |
| 服务使用另一个未信任的临时根证书 | 2300060，未接收应用响应 |
| 第二块少一个字节 | 提示分块长度不符，停止 |
| 首块改动一个字节，长度不变 | [完整性校验失败](screenshots/loopback-rejected.png) |
| 测试端临时返回 302 | 2300047，拒绝重定向 |
| 第二块延迟，按取消 | 显示正在取消，结束为已取消，停在 49,152 字节 |
| 取消后重试 | [4 个 Range 请求](screenshots/loopback-verified.png)，分别 49,152、49,152、49,152、28,988 字节，收到合成 WAV 176,444 字节。增量 SHA-256 与构建前预期 `2a950fff094ae7afeb29552d5c58b8486a1ee29795d66eac02ddb6715a43042c` 一致 |

## 在自己的调试环境复现

从 `harmonyos` 目录执行。请用独立可写测试目录、已安装的 SDK、Python 3 和 OpenSSL，且先确认 38471 端口空闲。程序只生成用于两天内局部测试的临时 TLS 证书，不能用于 HAP 签名。`TEST_ROOT` 和 `HDC_TARGET` 分别指向源码外的测试目录与本人专用模拟器。

```sh
python3 tests/pc_service_probe.py issue "$TEST_ROOT/test-tls"
python3 tests/pc_service_probe.py project "$TEST_ROOT/loop-project" "$TEST_ROOT/test-tls/public-ca.pem"
(
  cd "$TEST_ROOT/loop-project" || exit 1
  ohpm install --all &&
  hvigorw --mode module -p module=entry@default -p product=default -p buildMode=debug assembleHap --no-daemon
)
hdc -t "$HDC_TARGET" install -r "$TEST_ROOT/loop-project/entry/build/default/outputs/default/entry-default-unsigned.hap"
hdc -t "$HDC_TARGET" shell aa start -a EntryAbility -b io.github.dshwithdsh.mwbloopbacktest
hdc -t "$HDC_TARGET" rport tcp:38471 tcp:38471
python3 tests/pc_service_probe.py serve "$TEST_ROOT/test-tls"
```

在应用窗口按「开始验证」。分别使用 `--fault short`、`--fault corrupt`、`--fault redirect`、`--fault slow` 复测。测试结束后停止进程，用 `hdc -t "$HDC_TARGET" fport rm tcp:38471 tcp:38471` 移除本次调试转发，移除本次生成的测试密钥和测试应用。不要提交证书目录、登录令牌或系统日志。

## 在融合开发引擎上应如何验证

不使用 HDC 转发。先在目标机器的 Linux 环境运行发行材料中的 `pc_service_probe.py issue`，只把 `public-ca.pem` 提供给开发机生成测试工程。私钥留在创建它的环境。给独立测试包配置匹配的调试签名，安装在对应真机。Linux 内运行 `serve`，按[华为设置说明](https://consumer.huawei.com/cn/support/content/zh-cn16114638/)启用指定 TCP 端口的 localhost 转发。确认正常路径、关闭转发、错误证书、用户取消、合盖及恢复。验证局域网其他设备不能访问，确认实际映射是否能到达仅在客体回环上监听的进程。若无法到达，保留失败证据，避免放开监听范围。

这一步独立验证主机和客体的连接。仍需另外核实具体内容的导出授权、用户配对、服务生命周期、上架、容器镜像、落盘和撤权处理。
