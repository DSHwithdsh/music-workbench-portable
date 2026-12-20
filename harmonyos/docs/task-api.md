# 工作台下载服务接口

实现位于 [service](../service) 和 [AMDLClient.ets](../entry/src/main/ets/adapters/AMDLClient.ets)。这是为鸿蒙新增的协议，Windows 和 macOS 0.4.1 未提供这些路由。路径根为 `/api/v1/`，连接文件及能力协商版本为 `protocol=2`。早期 [companion 实验](../tests/companion/README.md) 的连接文件不通用。

## 建立连接

1. 用户在自己的电脑上明确启动服务。默认只监听 `127.0.0.1:17890`。也可用 `--host` 绑定本机指定的私网 IPv4 地址，不接受域名、公网地址和所有网卡通配符。
2. 选择服务新建的 JSON 文件，其中只有 `protocol`、`host`、`ca`、`pin`。文件指纹取原始字节的 SHA-256 前 20 个小写十六进制字符。用户对照服务窗口确认，客户端使用本次 CA 和固定的公钥摘要，不安装系统根证书。
3. 所有路由使用 HTTPS。配对成功后携带 `Authorization: Bearer <session>`。请求有 JSON 正文时使用 `Content-Type: application/json` 和明确的长度，上限 32 KiB。无正文的控制请求长度为 0。服务拒绝未知请求字段、路径参数以外的查询字符串、跨站 Origin 和不匹配的 Host。
4. 一次性六位码最多尝试 5 次，120 秒过期。令牌只在进程内有效，寿命 2 小时。普通共享模式同时最多 4 个会话。关闭连接撤销本会话。服务运行上限 12 小时。重启服务后重新选择新连接文件。不得对外分发运行中的配对码、凭据、会话或完整日志。

### 单次本机配对

`--desktop` 模式只允许 127.0.0.1。在原协议 2 上为 `health` 增加可选布尔字段 `desktop_session`。向导先在本地拒绝非回环目标，再验证 HTTPS 证书和固定公钥、服务名、协议、块长和本机模式。首次检查不发配对码，点「配对」前复查。旧服务没有此字段，可使用普通配对。服务不接受应用发来的进程命令。

加 `--link-text` 后不创建公开连接文件。终端输出一行 `MWB2.` 前缀加标准 Base64。解码结果与原文件字节完全相同，含末尾 LF，仍按原规则核对指纹。输入限 8192 字符，允许终端折行。配对码、CA 私钥和会话不会放入该文本。输入不会写入设置。

本机服务启动后 10 分钟内只允许一次成功配对。授权的 `disconnect` 释放任务并回复 `closed=true` 后关停监听，未授权请求不会触发关停。服务端还会在会话到期时退出。客户端正常关窗会尝试断开，网络故障或进程被强制终止时仍可能需要到终端按 Ctrl+C。重启后重新核对身份。旧任务和令牌不会移交给新进程。

## 路由与结果

| 方法和相对路径 | 输入 | 成功结果 |
| --- | --- | --- |
| GET `health` | 无凭据 | `service=musicworkbench-amdl`、`protocol=2`、`block=262144`。仅本机模式附加 `desktop_session=true` |
| POST `pair` | `pairing_code` 字符串 | `token` 与 `expires_in` |
| GET `capabilities` | 会话 | `assets` 为可查询文件数，`page_size=50`，`authorized_exports=true`，`subscription_export=false`，另含 `operations`、服务名称、版本和块长 |
| POST `search` | `term`、`kind`、`format`、`offset`，不带链接或用空数组 | 文件清单。空关键词列出全部，多个词同时匹配 |
| POST `availability` | 非空 `links`，至多 50 个 | `counts` 和输入顺序一一对应，每项为匹配歌曲数。相同歌曲 ID 的多个版本合计 1 首 |
| POST `metadata` | 非空 `links`、可选 `format` 与 `offset` | 同样的文件清单，按链接、曲序或歌单顺序排出，不返回没有音频的目录条目 |
| POST `tasks` | `asset_id` 与请求头 `Idempotency-Key` | 首次 201，重复同一提交 200，返回同一个任务 |
| GET `tasks/{id}` 或 `tasks/{id}/progress` | 仅任务所属会话 | 当前任务 |
| POST `tasks/{id}/pause`、`resume` | 无正文 | 暂停、继续传输。重复控制返回当前状态 |
| POST `tasks/{id}/cancel`、`retry` | 无正文 | 取消未完成的交付，或重试失败的准备和读取。取消后新建任务 |
| GET `tasks/{id}/artifacts` | `Range` 与 `If-Match` | 206 二进制片段 |
| POST `tasks/{id}/verify` | `verified_sha256` 和 `received_bytes` | 服务确认完整交付，重复回执仍返回已完成 |
| POST `disconnect` | 无正文 | `closed=true`，清除会话和关联任务 |

可用来源由服务所有者选择。HAP 不传路径、命令、登录会话、音频下载 URL 或用户原始分享文本。链接只传地区、类型和编号。`kind` 的检索字段可空或为 `song`、`album`、`artist`，链接还支持 `playlist`。音源筛选接受空字符串、WAV、FLAC、ALAC、AAC 和 MP3。要保存的格式在 HAP 选取，不影响服务的音源列表。

响应的可选字段 `albumArtist` 表示专辑艺人。旧服务未提供时按歌曲艺人归档。

### 区分整曲和片段

文件清单可带 `durationMs`，表示从独立曲目信息得到的时长，单位为毫秒。省略或 0 表示未知，正数应是 JSON 安全整数。服务从成品事件的 `track.attributes.durationInMillis`、专辑或歌单中同一首歌的 `attributes.durationInMillis`、自定义清单的 `durationMs` 读取。清单序列化保留已知值。旧服务仍可使用。用 Windows 和 macOS 0.4.1 的任务报告离线生成清单时，`verified` 只提供路径和摘要，无法推断原曲时长。

直接从 Apple 曲库选歌时，客户端还会核对当次选中的地区、歌曲编号和所属专辑或艺人。匹配成功后可在本地使用目录中的 `trackTimeMillis`，不会按相似名称推断。多个有效时长取最大值。仅有粘贴链接、缺少歌曲编号或未展开曲目时，可能只能使用文件来源提供的时长。

服务的 `verify` 只确认所交付的字节和摘要。客户端在保存和复用已有成品前另读音频时长。若比已知时长短 **超过 2000 毫秒**，客户端提示可能是片段，保留已有文件。这个容差用于处理取整、编解码补齐及裁边。无参考时长时仍检查文件长度、摘要和音频信息，无法单凭这些检查确认乐曲是否完整。参见[双系统验证](../../validation/harmonyos-v0.1.0/full-track.md)。

### 按编号查找

下面的请求使用合成编号。

```json
{
  "links": [
    {"country":"us","kind":"album","id":"9200000000000000001"},
    {"country":"us","kind":"playlist","id":"pl.mwb-qa"}
  ],
  "format": "",
  "offset": 0
}
```

编号始终使用字符串，避免长 ID 丢失精度。`items` 每页最多 50 份，`total` 是匹配文件数，`offset` 从 0 开始，`unmatched` 是未命中链接数。空结果仍为 HTTP 200 和空数组。地区受限的条目只匹配同区。曲目字段如下。

| 字段 | 类型与含义 |
| --- | --- |
| `asset_id` | 本次启动随机生成的 32 个十六进制字符。只能提交目录里的这一项 |
| `title`、`artist`、`album` | 清理过的展示文本，不作为原始路径使用 |
| `adamId`、`artistId`、`collectionId`、`playlistId`、`country` | 字符串，未知时为空。未匹配编号时可以改用关键词搜索 |
| `track`、`disc`、`sampleRate`、`bitDepth` | 非负整数，0 表示未知 |
| `format`、`bytes` | 音源格式和字节数，44 B 到 8 GiB |

### 收取文件

服务在同一会话内保存最多 1000 个幂等键。键为 16 至 64 个字母、数字、下划线或短横线。每会话最多同时保留 4 个未结束的准备或传输。客户端每次运行一首，按需暂停，避免并发写满磁盘。

`task_id` 和 `asset_id` 标识任务及来源。`size_bytes` 是完整音频长度，`prepared` 是生成摘要时读过的字节数，`sent` 是服务连续发送到的位置。它们不等于客户端已落盘的字节数。`sha256` 就绪后固定，`problem` 是固定错误代号。

- `preparing` 阶段核对本地文件身份并计算摘要。HTTPS 来源使用所有者在清单中固定的长度和摘要。
- `ready` 时每次发送一个显式区间，例如 `Range: bytes=0-262143`。最后一段按文件长度截短。`If-Match` 为双引号包裹的 64 位小写十六进制摘要。可重复读取已发送部分，不能跳过未发送部分。
- 成功响应同时验证 `application/octet-stream`、`Content-Range`、`ETag` 和实际长度。对 HTTPS 来源，服务重新向指定来源请求该段。不跟随重定向。
- `paused` 保留进度。`failed` 可重试。`canceled` 为终态。连接中断后 HAP 在当前会话保留暂存描述符，恢复时重新核对目录和长度。没有跨服务重启的断点承诺。丢弃完整缓冲并准备重新下载时，客户端先请求撤销旧任务，避免持续占用并发名额。新请求仍须匹配同一源文件的摘要。
- 客户端回读完整音频并检查格式、摘要，保留原件或转码、校验和保存新文件后，再用源音频的摘要和字节数确认。`completed` 表示这份收取已确认。协议不把服务发完最后一段视作用户已经保存。回执丢失时客户端重新打开成品、比较文件身份和完整摘要后重发确认，不重复落盘。

### 异常

| 状态 | 工作台处理 |
| --- | --- |
| 400 | 请求或筛选条件无效，修正后重试 |
| 401 | 配对码错误、过期或会话结束，需要重新配对 |
| 403 | 来源不提供该文件，或请求不属于本服务的本地接口 |
| 404 | 任务或资源不可见，重新检索 |
| 409、412、416 | 任务冲突、摘要或范围不符，停止写入后复核 |
| 429 | 达到当前服务的任务限制 |
| 502、连接错误或超时 | 来源、服务或网络异常。提示检查连接，不显示成空曲库 |

[服务端测试](../service/api_test.go)覆盖请求限制、隔离、幂等、内容变更、复用回执、分段和 HTTPS 来源。[曲目清单测试](../service/collection_test.go)覆盖部分专辑、曲序和分页。

## 原生离线来源

[DownloadSource](../entry/src/main/ets/adapters/AMDLClient.ets) 把检索、可用数量、创建任务、状态、分段读取和断开提供给同一队列。HTTPS 协议仍为第 2 版。切换或断开来源同时清除旧的 Apple 搜索结果可用性筛选。

[ArchiveClient](../entry/src/main/ets/adapters/ArchiveClient.ets) 使用本机目录描述符，不打开端口，也不产生配对码。支持单份至多 16 MiB、10000 个成品的任务报告或带 SHA-256 的第 1 版本地清单。原始报告允许在所选目录内依次匹配去掉旧盘符和上层目录后的路径后缀。便携清单只认精确相对路径。任何一种都须先核对文件 SHA-256 和音频格式。只读取选定目录内的常规文件，逐层拒绝符号链接、隐藏目录及标签备份。路径、校验值不符或与源歌曲编号冲突的项目跳过。每一块读取重新检查目录及文件身份，暂停后不保留源文件句柄，发布前再检查已接收内容。关闭即清空本次来源，无自动重新授权。

## 原生直连 HTTPS 文件目录

原生客户端可直接读取与 `--write-origin-catalog` 相同的第 1 版清单。选定文件中的 `items[].object` 必须为未编码的相对对象名，`allowExport` 必须为真，要求 SHA-256、字节数、标题和音频格式。额外的 URL、信任配置和凭据字段不会用于连接。不支持在同一份直连清单中混入本机路径。服务端及本机导入仍分别使用既有格式。

两种入口共用同一套索引和下载队列，均需用户主动核对。

- 选择本机文件时上限 16 MiB，用户再指定 HTTPS 目录。
- 点「通过清单链接 → 读取并核对」时，使用用户粘贴的 HTTPS `.json` 最终地址。要求 200、UTF-8、最多 2 MiB，不接受重定向和压缩传输。响应类型为 `application/json`、`text/plain` 或 `application/octet-stream`。音频基址固定为该链接的父目录。不会自动尝试其他域名、端口或上层目录。400 系列错误不会产生可下载条目。两种方式都限制为 10000 项。

当前接受标准域名或点分十进制 IPv4、可选端口和目录，不支持带账号、查询和片段的地址、短域名或 IPv6 字面量。逐段编码对象名。系统证书验证，禁止重定向。仅在本次会话中使用可选的文件服务访问令牌。每段使用 HTTP GET、`Accept-Encoding: identity` 和单段 `Range`，检查 206、`Content-Range` 和实际长度。响应规则见 [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html#name-206-partial-content)。开发依据为 [Network Kit HTTP](https://developer.huawei.com/consumer/cn/doc/harmonyos-references/js-apis-http)、[RCP](https://developer.huawei.com/consumer/cn/doc/harmonyos-references/remote-communication-rcp) 和配套 SDK 声明。

应用在点击「读取并核对」或「核对可下载歌曲」时按清单逐首取首字节。403、404、410 略过，401 提示检查令牌。超时、证书、长度、状态码等异常不产生部分索引。核对完成后检索在本机进行，Apple 查询词和编号不会发给文件源。下载中来源变化在读取或校验时提示。直连不发送配对、任务和回执请求，队列在客户端维护。此模式与带配对协议的独立服务可以分别使用。

## 服务端 HTTPS 来源检查

`--probe-origin` 只在操作者明确选择后于建立索引阶段执行。使用固定 HTTPS 前缀和清单内对象，请求 `Range: bytes=0-0`，要求 206、准确的 `Content-Range`、原始编码以及恰好 1 字节。来源返回 401、403、404 或 410 时略过对象。网络错误、错误长度、重定向及其他异常使本次检查失败。全部不可用不会启动空服务。清单内容、上游链接及上游凭据不在响应中。

传输中的对象被移除时，将上游 404 或 410 映射到 404。中途连接失败保留已收到的连续区间，可在原会话重试。如校验失败则清掉本次未发布数据，下次从头读取。`--write-origin-catalog` 从已验证的工作台报告建立远程清单，不会主动上传。以上保留现有第 2 版客户端接口。
