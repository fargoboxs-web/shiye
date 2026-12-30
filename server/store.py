"""所有人的收藏文字，存在一个 SQLite 里：<做书台目录>/shiye.db。每一行都写明是谁的，每一次读写都要先说是谁。

配图是文件，留在这个人的 inbox/xiaohongshu/ 下，表里只记路径。agent 碰不到这个库，它看的是从库里导出的 work/*.jsonl。
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from contextlib import closing
from pathlib import Path

COLS = ("id", "source", "kind", "time", "title", "author", "url", "text", "summary", "note", "tags", "images", "fav_rank")
LISTS = ("tags", "images")
SCHEMA = f"""create table if not exists notes (
  person text not null, {', '.join(c + (' integer' if c == 'fav_rank' else ' text') for c in COLS)},
  saved_at text not null,          -- 哪天存进来的
  issue text,                      -- 哪一期看过它，空的是还没用过
  primary key (person, id))"""


class Store:
    def __init__(self, path: Path):
        self.path = path
        with closing(self.open()) as db, db:
            db.execute(SCHEMA)
        path.chmod(0o600)

    def open(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def add(self, person: str, rows: list[dict]) -> None:
        """同一条再来一次就更新内容，哪一期用过的不动。"""
        now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
        vals = [[person, *(json.dumps(r.get(c) or [], ensure_ascii=False) if c in LISTS else r.get(c) for c in COLS), now] for r in rows]
        with closing(self.open()) as db, db:
            db.executemany(f"insert into notes (person, {', '.join(COLS)}, saved_at) values ({', '.join('?' * (len(COLS) + 2))}) "
                           f"on conflict (person, id) do update set {', '.join(f'{c} = excluded.{c}' for c in COLS if c != 'id')}", vals)

    def notes(self, person: str) -> list[dict]:
        """最近收藏的在前：先看哪次取的，再看收藏列表里的顺序。"""
        with closing(self.open()) as db:
            rows = db.execute("select * from notes where person = ? order by substr(saved_at, 1, 10) desc, fav_rank", (person,)).fetchall()
        return [{k: json.loads(r[k]) if k in LISTS else r[k] for k in r.keys() if k != "person"} for r in rows]

    def use(self, person: str, issue: str) -> None:
        with closing(self.open()) as db, db:
            db.execute("update notes set issue = ? where person = ? and issue is null", (issue, person))

    def forget(self, person: str) -> None:
        with closing(self.open()) as db:
            db.execute("pragma secure_delete = on")
            with db:
                db.execute("delete from notes where person = ?", (person,))
