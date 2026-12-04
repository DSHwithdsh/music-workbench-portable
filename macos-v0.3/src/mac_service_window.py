"""Display the last service check without issuing another service command."""
from tkinter import messagebox


def show_status(parent, *, port_state):
    endpoints = (10020, 20020)
    ready = sum(bool(port_state.get(port)) for port in endpoints)
    heading = ("下载服务尚未启动", "下载服务部分就绪", "下载服务已就绪")[ready]
    lines = [f"本机端口 {port}　{'已就绪' if port_state.get(port) else '未就绪'}" for port in endpoints]
    messagebox.showinfo("解密服务", heading, detail="\n".join(lines), parent=parent)
