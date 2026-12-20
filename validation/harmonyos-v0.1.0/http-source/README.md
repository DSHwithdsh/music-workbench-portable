# 直连下载测试样例

此目录只含一段自行合成的双声道 WAV、生成脚本与[第一版 HTTPS 清单](sample.json)。C、E、G、高音 C 各持续半秒，全长 2 秒，44.1 kHz、16 位，352844 字节。没有录音、真实曲库编号、用户路径、服务器地址或凭据。使用普通的 HTTPS 分段下载需要两段。

最简单的用法是在「下载与任务 → 导入已有下载 → 通过清单链接」粘贴 [sample.json 的原始地址](https://raw.githubusercontent.com/DSHwithdsh/music-workbench-portable/6a5fb383fb8cffa13e279bc4df0cdb1b8812196c/validation/harmonyos-v0.1.0/http-source/sample.json)，点击「读取并核对」。[实测步骤](../direct.md)中还保留了手动指定目录的方法。

在空白位置重新生成可运行 `python3 -B make_sample.py <尚不存在的输出目录>`。核对 `sample.json` 中的文件字节数和 SHA-256。使用 `--origin` 的服务可将此目录作为固定的 HTTPS 文件根，原生直连则由用户在主应用内指定所在目录。保留中文、空格、`#`、`&` 和 `%` 的原始文件名。
