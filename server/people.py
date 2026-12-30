"""谁在用：每人一个工作目录 people/<id>/，一本账 who/<id>.json（在工作目录外面，agent 碰不到）。

不用注册：粘一个小红书主页链接就开一个新的。主页谁都能粘，所以它不当身份用；身份是开户时随机生成的一把钥匙，存在这台手机的 cookie 里，
换手机用「我的链接」带过去。同一个主页在两台手机上各开一次，就是互相看不见的两个人。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import re
import secrets
import shutil
import threading
from pathlib import Path

from adapters.xiaohongshu.link import who

from .desk import Desk, Oops, read_json, write_json
from .store import Store

TOKEN = re.compile(r"([0-9a-f]{16})\.([\w-]{32})")


class People:
    def __init__(self, base: Path, limit: int):
        self.base, self.limit, self.lock, self.desks = base, limit, threading.Lock(), {}
        for d in ("people", "who"):
            (base / d).mkdir(parents=True, exist_ok=True, mode=0o700)
        self.store = Store(base / "shiye.db")

    def begin(self, link: str) -> str:
        """开一个新的，返回钥匙。"""
        if not who(link[:2000]):
            raise Oops("没认出来。在小红书点「我」，右上角分享，复制链接，再粘到这里")
        with self.lock:
            if len(list((self.base / "who").glob("*.json"))) >= self.limit:
                raise Oops("名额满了，过几天再来")
            uid, key = secrets.token_hex(8), secrets.token_urlsafe(24)
            write_json(self.base / "who" / f"{uid}.json", {"key": hashlib.sha256(key.encode()).hexdigest(), "profile": link.strip()[:2000], "since": dt.date.today().isoformat()})
        return f"{uid}.{key}"

    def desk(self, token: str | None) -> Desk | None:
        """钥匙对得上才给，给的永远是这把钥匙自己的那一张。"""
        m = TOKEN.fullmatch(token or "")
        with self.lock:
            me = read_json(self.base / "who" / f"{m[1]}.json", None) if m else None
            if not me or not hmac.compare_digest(me["key"], hashlib.sha256(m[2].encode()).hexdigest()):
                return None
            if m[1] not in self.desks:
                self.desks[m[1]] = Desk(self.base / "people" / m[1], me["profile"], self.store)
            return self.desks[m[1]]

    def forget(self, token: str) -> None:
        """删掉这个人的全部东西，包括 Claude Code 自己留的会话记录。"""
        desk = self.desk(token)
        if not desk:
            return
        desk.close()
        with self.lock:
            uid = desk.home.name
            (self.base / "who" / f"{uid}.json").unlink(missing_ok=True)
            self.desks.pop(uid, None)
            self.store.forget(uid)
            shutil.rmtree(desk.home, ignore_errors=True)
            shutil.rmtree(desk.agent.transcripts, ignore_errors=True)
            desk.agent.links.unlink(missing_ok=True)
