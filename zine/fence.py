"""做书台里跑的命令只能碰这一个人的工作目录。

agent 能给 run.py 传路径（期目录、书的文件、输出位置），笔记里又可能夹着骗它的话，所以在 Python 打开文件的地方拦，不逐个参数检查。
读：家目录和别人的工作目录里，只有自己的、仓库和 Python 自己的能读。写：只有自己的工作目录和临时目录。
"""
from __future__ import annotations

import os
import site
import sys
import tempfile
from pathlib import Path

WRITES = {"os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.link", "os.symlink", "os.truncate", "os.chmod", "os.utime", "shutil.rmtree"}
LISTS = {"os.listdir", "os.scandir"}


def up(home: Path, root: Path, links: str) -> None:
    real = os.path.realpath
    home_, root_, given = real(home), real(root), real(links)
    mine = [home_, real(tempfile.gettempdir())]
    tools = [root_, real(sys.prefix), real(sys.base_prefix), real(site.getusersitepackages()), *map(real, sys.path[1:])]
    closed = [real(Path.home()), os.path.dirname(home_), real(Path.home() / ".config" / "shiye")]
    inside = lambda p, dirs: any(p == d or p.startswith(d.rstrip("/") + "/") for d in dirs)  # noqa: E731

    def check(p, write: bool) -> None:
        if not isinstance(p, (str, bytes, os.PathLike)):
            return                                          # 已经打开的文件号
        p = real(os.fsdecode(p))
        if inside(p, mine[:1]) or p == "/dev/null" or (p == given and not write):
            return
        if write and not inside(p, mine) or inside(p, closed) and not inside(p, tools):
            raise PermissionError("只能碰自己的工作目录")

    def hook(event: str, args: tuple) -> None:
        if event == "open":
            path, mode, flags = args
            check(path, any(c in mode for c in "wax+") if isinstance(mode, str) else bool((flags or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)))
        elif event in WRITES:
            for a in args[:2] if event in ("os.rename", "os.link", "os.symlink") else args[:1]:
                check(a, True)
        elif event in LISTS and args[0] is not None:
            check(args[0], False)

    sys.dont_write_bytecode = True
    sys.addaudithook(hook)


def from_env(root: Path) -> None:
    """SHIYE_LINKS 在，就是做书台里的 agent 在跑。"""
    if os.environ.get("SHIYE_LINKS"):
        up(Path(os.environ["SHIYE_HOME"]), root, os.environ["SHIYE_LINKS"])
