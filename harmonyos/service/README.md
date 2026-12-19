# Music 工作台下载服务

这是鸿蒙主应用的可选文件来源。可以直接使用一个只含自有音乐的目录、已经导出的 AMDL 文件，或一个允许下载的 HTTPS 文件源。用户不必给每首本地文件逐项填写许可。Apple 公开曲库只用于查找和查看信息。这里没有 Apple 账号登录，也不会把搜索结果中的试听片段当成整首歌。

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

## 已有 AMDL 资料

- 仅允许交付事件中出现的成品时，在上面命令中加 `--artifacts "/path/to/events.jsonl"`。对应 `AMDL_ARTIFACT::` 后的第 1 版记录。路径要能在当前服务的分享目录内解析。不要提供整个会话目录或调试日志。
- 可追加 `--collection "/path/to/album.json"` 或多份专辑、歌单清单。兼容 `albumData.id`、`albumData.type` 和 `tracks[].trackData` 或直接的 `tracks[]`。它按歌曲 ID 补充关联和顺序。没有相应文件的条目不会变成下载任务。
- 旧的 Windows 盘符或 Mac 绝对路径不能直接在 Linux 使用。目录内文件可以按相对路径列入清单。服务不会自动扫描其他磁盘或修改源文件。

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

清单也支持远程文件。由文件提供方给出固定的 `--origin` HTTPS 前缀和可信清单。将 `path` 替换成相对 `object`，加上 `format`、`bytes` 与小写十六进制 `sha256`。每个对象必须明确设为 `allowExport: true`。只含远程对象时可以省去 `--share`。需认证时，`--origin-token-file` 指向服务端当前用户私有的令牌文件，不能用 Apple 登录数据替代。不要把令牌放在命令行、连接文件或分享目录。来源须支持标准 HTTP 206 单区间读取。实际覆盖见[服务测试](api_test.go)。

## 自行编译与测试

在本目录中使用 Go 1.24 或更新版本，所有正常构建依赖均在 Go 标准库内。

```sh
go vet ./...
go test -count=1 ./...
CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -trimpath -buildvcs=false -o "$HOME/mwb-amdl-linux-arm64" .
```

在支持竞态检测的开发主机上另跑 `go test -race -count=1 ./...`。运行上游兼容性测试见[源码核查](../docs/amdl-source-analysis.md)。接口细节见[任务协议](../docs/task-api.md)。
