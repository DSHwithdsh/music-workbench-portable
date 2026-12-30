"""Explicit, unprivileged Mac deployment. No implicit local server lookup."""
from pathlib import Path
import tempfile
import time

import nd_release
import nd_service


class Deployment:
    def __init__(self, stop):
        self.stop = stop
        self.offer = None
        self.progress = lambda data: None
        self.cancelled = lambda: self.stop.is_set()

    def run(self, action, port=4533, music="", package="", version="", address="", deployment=""):
        port = nd_service.valid_port(port)
        state = nd_service.probe(port, music if action in ("probe", "install") else "")
        if action == "probe":
            return state
        if action != "install" and (not state["owned"] or state["port"] != port or deployment != state["deployment"]):
            raise ValueError("仅能维护由本组件部署的本机实例，其他服务器请使用连接功能")
        if action == "check":
            self.offer = None
            candidate = nd_release.release()
            if nd_release.number(candidate["version"]) <= nd_release.number(state["version"]):
                return dict(state, detail="当前本机服务器已是最新稳定版。")
            self.offer = (candidate, state["version"], time.monotonic() + 600, state["deployment"])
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
            if not self.offer or self.offer[1] != state["version"] or self.offer[2] < time.monotonic() or self.offer[3] != deployment:
                raise ValueError("请重新检查本机服务器更新")
            entry = self.offer[0]
            target = entry["version"]
            if not version or target != version:
                raise ValueError("所选版本已改变，请重新检查更新")
        elif action not in ("local", "lan", "backup", "restart", "remove", "start", "stop"):
            raise ValueError("未知本机服务操作")
        with tempfile.TemporaryDirectory(prefix="MW-ND-") as temp:
            candidate = None
            if entry:
                if package:
                    path = Path(package)
                    if path.name != entry["name"] or not path.is_absolute() or path.is_symlink():
                        raise ValueError("请选择原名的 Apple Silicon 版 tar.gz 安装包")
                else:
                    path = nd_release.fetch(
                        entry,
                        temp,
                        self.cancelled,
                        lambda pct: self.progress(dict(stage="download", percent=pct)),
                    )
                self.progress(dict(stage="verify", percent=100))
                binary = Path(temp) / "navidrome"
                candidate = dict(path=binary, version=target, binary=nd_release.unpack(path, entry, binary))
                if self.cancelled():
                    raise ValueError("下载已取消，未安装")
            self.progress(dict(stage="apply", percent=100))
            nd_service.apply(action, port, music=music if action == "install" else "",
                             package=candidate, address=address, expected_id=deployment)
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
                "lan": "已切换到指定的私网地址。请使用新地址连接。",
                "local": "已切回仅本机访问。",
            }[action],
        )
