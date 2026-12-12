"""Display the last service check without issuing another service command."""
from tkinter import messagebox


def service_guidance(port_state):
    """Describe the cached endpoints, not the account or Docker's current state."""
    endpoints = (10020, 20020)
    ports = port_state or {}
    readings = [ports.get(port) for port in endpoints]
    if None in readings:
        heading, hint = "下载服务状态尚未确认", "需要下载时，请先刷新服务状态。"
    elif all(readings):
        heading, hint = "下载服务已就绪", "两个端口均已响应，可以返回队列开始下载。"
    elif any(readings):
        heading, hint = "下载服务部分就绪", "请查看服务终端中的启动或登录提示，待两个端口就绪后再开始下载。"
    else:
        heading, hint = "下载服务尚未启动", "如需下载，请在队列或设置中准备下载环境，再刷新状态。"
    lines = [f"本机端口 {port}　" + ("未检查" if value is None else "已就绪" if value else "未就绪")
             for port, value in zip(endpoints, readings)]
    return heading, "\n".join(["上次检查：", *lines, "", hint, "本地转码、标签和音乐库不需要下载服务。"])


def show_status(parent, *, port_state):
    heading, detail = service_guidance(port_state)
    messagebox.showinfo("解密服务", heading, detail=detail, parent=parent)
