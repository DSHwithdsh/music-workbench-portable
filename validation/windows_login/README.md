# 冻结版 Windows 登录回归

将本目录的三个测试文件复制到独立测试目录，在其中将便携包装到 `app`。使用 Visual Studio x64 Native Tools 命令提示符，在该目录运行下列命令。首次和再次登录检查只使用合成数据与本机回环端口，测试目录中的 WSL 模拟程序只识别测试发行版。

```bat
mkdir simulated-windows\System32
cl /nologo /O2 /D_CRT_SECURE_NO_WARNINGS fake_wsl.c /Fe:simulated-windows\System32\wsl.exe
copy "%SystemRoot%\System32\mswsock.dll" simulated-windows\System32\
python -X utf8 frozen_protocol.py win032 app\service-tools\ServiceManager.exe corrected
python -X utf8 positive_session.py app\service-tools\ServiceManager.exe sessions032
```

保留真实系统的 Winsock 提供程序可使测试中的冻结 EXE 正常使用回环套接字。请使用空闲的 10020、20020 端口。复核 v0.3.1 时，可在单独的旧版测试目录使用 `original` 模式运行第一个 Python 命令。每次选择新的测试名称，报告会写入 `runs` 下的对应子目录。
