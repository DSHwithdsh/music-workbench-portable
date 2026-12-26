# Music 工作台下载服务

这是鸿蒙主应用的可选文件来源。可以直接使用一个只含自有音乐的目录、已经导出的 AMDL 文件，或一个允许下载的 HTTPS 文件源。用户不必给每首本地文件逐项填写许可。Apple 公开曲库只用于查找和查看信息。这里没有 Apple 账号登录，也不会把搜索结果中的试听片段当成整首歌。

## 在 openEuler 取整曲，再离线交给工作台

在解压后的开发包目录运行。两条命令彼此独立。第一条直接查询 Apple 美国区公开目录里的《Nocturne》，只显示编号、曲名、艺人和时长。第二条从本项目的公开测试目录下载 192 秒的合成曲《落日回旋》。这两首歌不同。无需登录。

```sh
bash service/start.sh --lookup-apple --apple-link 'https://music.apple.com/us/song/id/531446365'

bash service/start.sh --fetch-to ./我的测试曲 \
  --catalog-url 'https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/3859ba67e141c691a24a939607727261cb4199fc/validation/harmonyos-v0.1.0/http-source/full.json'
```

完成后可离线运行下面这条命令，再按工作台的「本机服务设置」配对。指向清单后只会共享列出的成品。还可直接在工作台选择导入本地清单和音频文件夹。

```sh
bash service/start.sh --share ./我的测试曲 --catalog ./我的测试曲/catalog.json
```

### 按 Apple 链接选歌

换成自己有权导出、且提供完整文件的 HTTPS 清单。按下方命令传入编号匹配的 Apple Music 分享链接。示例域名需要替换。音频只从指定清单的相对位置获取。没有对应文件就提示未找到，不创建成品目录。

```sh
bash service/start.sh --fetch-to ./本次选曲 \
  --catalog-url 'https://media.example.invalid/music/exports.json' \
  --apple-link 'https://music.apple.com/us/song/id/531446365' \
  --lookup-apple --fetch-format AAC
```

- 仅用 `--apple-link` 时，在清单内按地区和编号选歌，支持单曲、专辑中的单曲、整张专辑和歌单。成品以清单里有文件的歌曲为限。多种版本有歧义时，用 `--fetch-format` 选 ALAC、AAC、FLAC 或 WAV。这里保留原文件，格式转换在鸿蒙端完成。不指定链接时只接受一个匹配项。
- 加 `--lookup-apple` 后，仅向 Apple 发送链接里的公开地区和编号，查询单曲或专辑，最多返回 200 条。歌单请直接用清单。来源的访问令牌只用于文件服务。公开查询失败、编号冲突或时长不符时停止。
- 清单格式见下文。远程项目须明确允许导出并提供字节数和 SHA-256。按链接取歌需要 `adamId`。需要可靠的 `durationMs` 或上述公开查询结果。M4A 仅支持单音轨、非分片的普通 AAC 或 ALAC。WAV 限整型 PCM。FLAC 核对流信息和音频起始位置。文件头检查无法代替完整解码或证明录音身份。
- 请指定一个**还不存在**的输出目录。父目录需存在、可写并有足够空间，允许在同一个文件系统内改名。支持选外置盘。程序在同一磁盘的隐藏临时目录逐段接收，核对成品和清单后整批保存。每段 256 KiB，临时故障最多重试两次。来源拒绝访问或文件不存在时直接停止。中断退出后需重新执行，无法跨进程续传。强制关机可能留下 `.mwb-incoming-*` 临时目录。
- 取歌和公开查询都不启动监听。原有仅配对模式仍可直接流式接收，无需预先保存一份音乐。发布用服务没有集成第三方 Wrapper，无法直接从 Apple 获取整曲文件。详见[移植验证](../../validation/harmonyos-v0.1.0/openeuler-fetch.md)。

## 使用同机启动器

先看[开发包说明](../docs/development-kit.md)。在开发包根目录运行以下命令，一次选择一条。源码目录没有随包程序和摘要。普通用户即可运行，切勿对来自其他人的脚本使用提权。

```sh
bash service/start.sh --check
bash service/start.sh
bash service/start.sh --text --share ./Music
bash service/start.sh --share ./Music --artifacts ./events.jsonl
bash service/start.sh --share ./Music --report ./report.json
bash service/start.sh --share ./Music --catalog ./exports.json
bash service/start.sh --online
bash service/start.sh --catalog-url https://media.example.org/files/full.json --origin-token-file "$HOME/.mwb-access"
```

- `--check` 放在最前面，可组合来源参数。检查平台、个人目录、磁盘空间、启动程序摘要和实际来源。无其他参数时只使用随包测试曲，同时核对其摘要。校验可以发现不完整的开发包，仍需从可信位置取得软件及包外摘要。
- `--online` 在终端读取直链，使用 `--catalog-url` 同一套规则。仅限不含账户、查询、片段的固定 HTTPS 链接。清单和每个对象共用一个目录前缀，远程条目使用 `object`。自动核对可读性。仅当指定服务确实要求文件访问令牌时，使用 Linux 私有目录下权限为 0600 的文件。不要把令牌放进共享目录、链接、终端历史或 HAP。
- 启动器默认使用 `--desktop`，仅监听 127.0.0.1，最多一次配对。可写目录中生成新连接文件。只读目录自动改用 `--link-text`，可用 `--text` 主动选择。两种方式提供相同的公开信息。检查连接后仍需对照指纹，在终端上查看本次六位码。
- 未配对 10 分钟、已连接 2 小时、收到本次断开请求或终端停止时退出。异常重启前核对本地源目录标识和可选清单或令牌文件的状态，重启最多两次。文件被移走、端口占用和输入有误时需手动处理。上次进程遭强制终止可能留下过期的公开文件，只选择当前终端指定的新文件。新的服务会话有新的证书和配对码。
- 脚本不使用 systemctl，不修改登录环境，也不启动或关闭虚拟机。服务与引擎的生命周期分开。普通共享模式、多个旧版报告和重定位参数可直接调用下方程序。

## 先用一个目录试试

开发包提供面向 openEuler ARM64 的命令行程序。先在自己的 Linux 环境准备一个仅包含可分享音频的新目录。文件夹扫描会包含子目录，使用前检查范围。请勿选择用户主目录或整块外置盘。

```sh
chmod +x ./mwb-amdl-linux-arm64
./mwb-amdl-linux-arm64 --share "$HOME/MusicExports" --public "$HOME/MWB-Link.json"
```

1. 把新生成的 JSON 文件放到鸿蒙应用能选择的位置。只需这一份公开文件。每次重新启动服务都使用新文件名，已有文件不会被覆盖。
2. 在「下载与任务」点「选择连接文件」，核对两边的指纹，输入终端上当前有效的六位配对码。请勿把配对码、会话或来源凭据发给他人。
3. 连接后可以直接检索歌名、专辑和艺人，空关键词列出全部。已有 Apple 编号时也可从 Apple 曲库勾选或粘贴链接。找不到编号可回到「歌曲检索」按名称找。
4. 选择输出目录，可保留原件或将无损音源转为多种格式。新装默认按艺人和专辑分目录，转码副本可选择补空标签。已下载文件由鸿蒙主应用管理，可以从完成的任务加入音乐库。
5. 「断开」撤销会话，Ctrl+C 停止服务。目录内容在启动时建立索引。新增、移动文件后请重启服务重新配对。

默认地址为 `127.0.0.1:17890`。同机运行仍需在目标华为 PC 验证系统 localhost 转发。若用户已有自己的另一台电脑，允许显式传入 `--host` 指定该机的私网 IPv4 地址。不要把服务暴露到公网。普通本地播放、转码、标签编辑、Apple 公开目录搜索均无需启动此服务。

## 接续 Windows 或 macOS 的工作台成品

0.4.1 的 `logs/<任务编号>.json` 里有已经归档的文件记录。选择自己要使用的那一份报告和对应的成品目录。报告可能包含原电脑路径和任务信息，留在自己的设备上，不要上传 GitHub 或交给其他人。

例如，原 Windows 输出目录为 `D:\音乐 Out`。将其内需要的成品保留相对路径复制或挂载到 `/media/Music`。在运行服务的环境里先检查，不开端口。

```sh
./mwb-amdl-linux-arm64 --share /media/Music --report ./task.json \
  --report-root 'D:\音乐 Out' --check
```

- 将 `--check` 换成 `--public ./MWB-Link.json` 即可配对。可重复指定 `--report`，最多 100 份报告，使用同一个原输出根目录，合计最多 10000 份成品。macOS 原路径可写作 `--report-root '/Volumes/旧盘/音乐 Out'`。原路径和当前成品目录相同时可省略 `--report-root`。
- 只采纳“完成”或“已跳过”并且有 `verified` 路径及 SHA-256 的成品，启动和发起下载时都会核对内容。失败、取消、仅有文件夹、路径超出范围、文件已改动等记录会跳过。全部不匹配时停止。不会回退到共享整个文件夹，也不会修改源文件。
- 单曲链接保留歌曲编号。整张专辑、歌单保留集合编号，单曲编号从音频现有标签读取。单独一个专辑编号不能推算出其中每首歌的编号。若曾修改音频标签导致原校验值失效，检查文件后，可另选专用目录独立共享。
- `--report`、`--artifacts` 和 `--catalog` 三种方式互斥。原始事件可能指向已清理的暂存文件，优先使用归档后的任务报告。

### 只带便携清单到新电脑

在能访问原始成品和报告的电脑上运行对应架构的服务程序。下面以 Apple Silicon Mac 上的开发工具为例。此操作离线完成，不开端口，不改动应用或原文件。

```sh
./mwb-amdl-darwin-arm64 --share '/Volumes/旧盘/音乐 Out' \
  --report ./task.json --write-catalog ./成品清单.json
```

把清单和对应的音频一起带走，保留音频的相对位置。清单包括相对文件名、校验值和可用的音乐编号，不含原盘符、原任务日志或登录资料。清单也属于用户自己的曲库信息，建议私下保管。在新环境运行 `./mwb-amdl-linux-arm64 --share /media/Music --catalog ./成品清单.json` 即可。文件内容发生变化会阻止使用旧清单。命令不会覆盖旧清单。

## 已有 AMDL 资料

若已知歌曲应有的时长，请保留成品事件、专辑或歌单中该歌曲的 `attributes.durationInMillis`。自定义清单可提供同义字段 `durationMs`，例如 3 分 12 秒填写 `192000`。服务会将这个值交给客户端。保存时若文件比歌曲应有的时长短了超过两秒，工作台会提示可能是片段。时长未知时可省略。详见[接口及限制](../docs/task-api.md#区分整曲和片段)。

- 仅允许交付事件中出现的成品时，在上面命令中加 `--artifacts "/path/to/events.jsonl"`。对应 `AMDL_ARTIFACT::` 后的第 1 版记录。路径要能在当前服务的分享目录内解析。不要提供整个会话目录或调试日志。
- 可追加 `--collection "/path/to/album.json"` 或多份专辑、歌单清单。兼容 `albumData.id`、`albumData.type` 和 `tracks[].trackData` 或直接的 `tracks[]`。它按歌曲 ID 补充关联和顺序。没有相应文件的条目不会变成下载任务。
- 对于事件文件中的旧绝对路径，改用上面的任务报告迁移方式，或列出相对路径清单。

## 自定义清单

`--catalog` 和 `--artifacts` 二选一。下例只交付用户明确列出的文件，编号为合成测试值。

```json
{
  "version": 1,
  "items": [{
    "path": "海岸线/潮汐.flac",
    "allowExport": true,
    "title": "潮汐",
    "artist": "合成音源",
    "album": "海岸线",
    "adamId": "9000000000000000002",
    "collectionId": "9200000000000000001",
    "artistId": "9100000000000000001",
    "track": 2,
    "disc": 1
  }]
}
```

```sh
./mwb-amdl-linux-arm64 --share "$HOME/MusicExports" --catalog "$HOME/collection.json"
```

本地条目可带小写十六进制 `sha256`，提供后必须通过校验。清单也支持远程文件。由文件提供方给出固定的 `--origin` HTTPS 前缀和可信清单。将 `path` 替换成相对 `object`，加上 `format`、`bytes` 与小写十六进制 `sha256`。每个对象必须明确设为 `allowExport: true`。只含远程对象时可以省去 `--share`。需认证时，`--origin-token-file` 指向服务端当前用户私有的令牌文件，不能用 Apple 登录数据替代。不要把令牌放在命令行、连接文件或分享目录。来源须支持标准 HTTP 206 单区间读取。实际覆盖见[服务测试](api_test.go)。

## 自行编译与测试

在本目录中使用 Go 1.24 或更新版本，所有正常构建依赖均在 Go 标准库内。

```sh
go vet ./...
go test -count=1 ./...
CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -trimpath -buildvcs=false -o "$HOME/mwb-amdl-linux-arm64" .
```

在支持竞态检测的开发主机上另跑 `go test -race -count=1 ./...`。运行上游兼容性测试见[源码核查](../docs/amdl-source-analysis.md)。接口细节见[任务协议](../docs/task-api.md)。

## 直接用已有的 HTTPS 文件服务

如果服务器里的文件与原工作台成品按相同的相对路径存放，可从任务报告离线生成 HTTPS 对象清单，免去手填音频信息、文件大小和校验值。

```sh
./mwb-amdl-linux-arm64 --share /media/Music --report ./task.json \
  --report-root 'D:\音乐 Out' --write-origin-catalog ./hosted.json
```

文件名必须和服务器对象名一致。用原始文件名，包括中文、空格、`#`、`&` 和普通的 `%`。不要预先编码路径。看起来已编码的 `%2F` 等名称会被拒绝。清单含标题、音频信息、相对位置和校验值，应自行保管。生成清单不会上传文件、创建网站或向来源发请求。

把下面的示例域名替换为自己的固定 HTTPS 地址。第一次可加 `--check`，只检查不监听。

```sh
./mwb-amdl-linux-arm64 --catalog ./hosted.json \
  --origin https://media.example.invalid/music/ --probe-origin --check
```

- `--probe-origin` 会向每个远程对象请求第一个字节并核对服务器返回的文件总长度。来源明确不提供的条目会略过。如果全部不可用、遇到网络错误、重定向、服务器不支持正确的单段读取或长度不一致，则停止并提示检查。去掉 `--check` 后可使用通过此检查的清单启动服务。
- 默认只读清单。未加 `--probe-origin` 时，检索命中表示清单包含该项，实际可读性在下载时确认。启用后，检索反映启动检查时的情况。来源变化后请重新启动服务。
- 来源要求访问令牌时，可加 `--origin-token-file` 指向私有文本文件。只使用文件服务为此用途发放的凭据。令牌不会发给工作台客户端。首次检查不会下载整首歌，实际保存前仍会回读并校验全部内容。暂时断网可在同一会话中重试。更换服务或关闭应用后需重新选择。
