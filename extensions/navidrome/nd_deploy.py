"""Explicit local-only workflow. Neither adding a connection nor opening a profile probes Windows."""

import ctypes
from ctypes import wintypes as wt
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import nd_release
import nd_service


def elevate(action, port, music, path, version):
    if not getattr(sys, "frozen", False) or os.name != "nt":
        raise ValueError("请使用已打包的 Windows 客户端部署服务器")

    class Launch(ctypes.Structure):
        _fields_ = [
            ("cbSize", wt.DWORD),
            ("fMask", wt.ULONG),
            ("hwnd", wt.HWND),
            ("lpVerb", wt.LPCWSTR),
            ("lpFile", wt.LPCWSTR),
            ("lpParameters", wt.LPCWSTR),
            ("lpDirectory", wt.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wt.HINSTANCE),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", wt.LPCWSTR),
            ("hkeyClass", wt.HKEY),
            ("dwHotKey", wt.DWORD),
            ("hIcon", wt.HANDLE),
            ("hProcess", wt.HANDLE),
        ]

    shell = ctypes.WinDLL("shell32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.WaitForSingleObject.argtypes = (wt.HANDLE, wt.DWORD)
    kernel.GetExitCodeProcess.argtypes = (wt.HANDLE, ctypes.POINTER(wt.DWORD))
    kernel.CloseHandle.argtypes = (wt.HANDLE,)
    job = Launch()
    job.cbSize = ctypes.sizeof(job)
    job.fMask = 0x40 | 0x100 | 0x400  # NOCLOSEPROCESS, NOASYNC, FLAG_NO_UI
    job.lpVerb = "runas"
    job.lpFile = sys.executable
    job.lpDirectory = str(Path(sys.executable).parent)
    job.nShow = 1
    job.lpParameters = subprocess.list2cmdline(
        ["--navidrome-setup", action, str(port), music, str(path), version]
    )
    if not shell.ShellExecuteExW(ctypes.byref(job)) or not job.hProcess:
        if ctypes.get_last_error() == 1223:
            raise ValueError("已取消 Windows 授权")
        raise ValueError("Windows 无法启动部署助手，请检查应用和系统权限")
    try:
        result = wt.DWORD()
        if kernel.WaitForSingleObject(job.hProcess, 0xFFFFFFFF) != 0 or not kernel.GetExitCodeProcess(
            job.hProcess, ctypes.byref(result)
        ):
            raise ValueError("无法确认部署结果，请刷新服务器状态")
    finally:
        kernel.CloseHandle(job.hProcess)
    if result.value:
        raise ValueError(
            {
                30: "部署请求与当前工作台或组件不匹配，请重新验证组件。",
                31: "Windows 拒绝访问，请检查本机目录和管理员授权。",
                32: "部署检查未通过，请检查现有服务、安装器、备份空间与端口。不会接管外部安装。",
                33: "Windows 未完成操作，请检查安装器、服务日志或网络后重试。",
                34: "升级校验失败，已恢复旧版服务、配置和数据库。",
                35: "升级未完成，自动恢复也未通过。已保留升级前备份，请暂勿重试。",
                36: "已有本机服务维护任务，请等待完成后刷新。",
                37: "请先在网页创建管理员。开放局域网还需要防火墙保护。",
            }.get(result.value, "服务器操作未完成，请刷新并检查服务状态。")
        )


class Deployment:
    def __init__(self, stop):
        self.stop = stop
        self.offer = None
        self.progress = lambda data: None
        self.cancelled = lambda: self.stop.is_set()

    def run(self, action, port=4533, music="", package="", version=""):
        port = nd_service.valid_port(port)
        state = nd_service.probe(port, music if action in ("probe", "install") else "")
        if action == "probe":
            return state
        if action != "install" and (not state["owned"] or state["port"] != port):
            raise ValueError("仅能维护由本组件部署的本机实例，其他服务器请使用连接功能")
        if action == "check":
            self.offer = None
            candidate = nd_release.release()
            if nd_release.number(candidate["version"]) <= nd_release.number(state["version"]):
                return dict(state, detail="当前本机服务器已是最新稳定版。")
            self.offer = (candidate, state["version"], time.monotonic() + 600)
            return dict(
                state,
                offer=candidate["version"],
                size=candidate["size"],
                detail="发现 Navidrome 官方稳定版。升级时暂时停止服务，先备份配置和数据库。",
            )
        target = nd_release.BASE
        entry = None
        if action == "install":
            if state["mode"] != "new" or not music:
                raise ValueError("请检查本机环境并选择独立的音乐目录")
            music = state["music"]
            entry = nd_release.release(target)
        elif action == "upgrade":
            if not self.offer or self.offer[1] != state["version"] or self.offer[2] < time.monotonic():
                raise ValueError("请重新检查本机服务器更新")
            entry = self.offer[0]
            target = entry["version"]
            if not version or target != version:
                raise ValueError("所选版本已改变，请重新检查更新")
        elif action not in ("local", "lan", "backup", "restart", "remove", "start", "stop"):
            raise ValueError("未知本机服务操作")
        with tempfile.TemporaryDirectory(prefix="MW-ND-") as temp:
            path = ""
            if entry:
                if package:
                    path = Path(package)
                    if path.name != entry["name"] or not nd_service.local_installer(path):
                        raise ValueError("请选择名称与官方一致的本机 MSI 安装器")
                    nd_release.verify(path, entry)
                else:
                    path = nd_release.fetch(
                        entry,
                        temp,
                        self.cancelled,
                        lambda pct: self.progress(dict(stage="download", percent=pct)),
                    )
                self.progress(dict(stage="verify", percent=100))
                nd_release.inspect_msi(path, target)
                if self.cancelled():
                    raise ValueError("下载已取消，未安装")
            self.progress(dict(stage="apply", percent=100))
            elevate(action, port, music if action == "install" else "", path, target)
        self.offer = None
        result = nd_service.probe(port)
        if action != "remove" and (not result["owned"] or (entry and result["version"] != target)):
            raise ValueError("部署后未能核对本机记录，请刷新")
        return dict(
            result,
            detail={
                "install": "本机服务已就绪。请打开网页创建首个管理员，再添加连接。",
                "upgrade": "升级成功，已核对服务和账号，升级前备份已保留。",
                "remove": "服务已卸载，音乐、数据库和备份仍保留。",
                "backup": "已创建数据库与配置备份。",
                "stop": "本机服务已停止。",
                "start": "本机服务已启动并通过监听检查。",
                "restart": "服务已重启并通过监听检查。",
                "lan": "已允许专用网络的本地子网。",
                "local": "已切回仅本机访问。",
            }[action],
        )
