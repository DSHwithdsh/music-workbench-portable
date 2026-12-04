# 历史验收与重跑方法

| 文件 | 适用范围 |
| --- | --- |
| [v0.2.2-mac-initial.json](v0.2.2-mac-initial.json) | 初次制作的 Apple Silicon v0.2.2。R2 另有构建记录。 |
| [v0.3.1-windows-layout.json](v0.3.1-windows-layout.json) | Windows v0.3.1 同版本排版修订，包括窗口边界、程序包校验和覆盖安装。最终交付记录另见 [v0.3.1.json](../v0.3.1.json)。 |
| [v0.3.2-public-release.json](v0.3.2-public-release.json) | v0.3.2 发布时的匿名下载和校验情况。 |
| [windows_studio_smoke.py](windows_studio_smoke.py) | Windows Tk 六页工作台和四个 MusicTag 页签历史回归脚本。现支持从命令行指定便携工具目录。 |

其他版本及 Mac 修订的逐项映射见[开发与验收索引](../../docs/history/README.md)。JSON 中的构建目录、预览和产物名均按检测时的状态保留。

## 在 Windows 重跑界面与编辑回归

从仓库根目录启动，使用带 Tk 的 Windows Python 和已安装的开发依赖，另准备解压后的 Windows 便携版。将示例中的 `--tools` 路径替换成其中含 `amdl` 和 `freac` 的工具目录。桌面会实际显示并操作应用及菜单。

```powershell
python -m pip install -r packaging/windows/requirements.txt
python validation/history/windows_studio_smoke.py --tools '..\MusicWorkbench\tools' 1 2
```

脚本使用临时应用配置、合成 FLAC 和生成的封面，覆盖六个页面、四个标签页、专辑网格、六种右键菜单、最小窗口、批量标签写入与恢复、封面替换、歌词时间偏移、路径重命名及歌词联动。网络匹配和音频设备由测试替身提供。两个缩放参数驱动应用的布局逻辑，跨显示器切换需单独实测。

在 v0.3.3 Windows 源码与随该版分发的工具上重跑，1×、2× 均各完成 3,448 项边界检查，每个缩放下都完成六次菜单打开与关闭，无裁切或回调错误。v0.3.1 当年的计数各为 3,445；该值随界面控件数量变化。
