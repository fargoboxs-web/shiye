"""做书台：一期从材料到成书的状态。真相都在工作目录的文件里（books.yaml、selection.json、cover.json、PDF）；
work/app.json 只记文件里没有的：做到哪一步、哪个会话、说过的话、在 app 里去掉了哪些。
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import yaml

import run as engine
from zine import inbox, translate

from . import env
from .agent import Agent
from .store import Store

ROOT = engine.ROOT
STAGES = ("material", "books", "plan", "making", "done")
STEPS = [("翻译", "外文篇一段对一段译成中文", ("正在翻译",)), ("写导语和脚注", "每篇一段说明、三到五条脚注", ("正在写导语",)), ("定刊名", "两个字，从这几篇里来", ("正在定刊名",)),
         ("画封面", "一篇一个颜色", ("正在画封面",)), ("排版", "排成 A5，自动调版面", ("正在排版",)), ("质检", "逐页量字号、空白、页码", ("正在逐页检查", "正在看检查"))]
FRESH = {"stage": "material", "date": None, "session": None, "busy": None, "error": None, "step": 0, "talk": [], "books_off": [], "pieces_off": [], "cost": None}
UPLOAD = {"books": (".epub", ".pdf", ".txt", ".md")}
PRIVATE = "看不到你的收藏，多半是没有公开。"


class Oops(Exception):
    """要直接给用户看的一句话。"""


def write_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


class Line:
    """大家排一条队：机器小，同时只让几个 agent 干活，先来先做。"""

    def __init__(self, width: int):
        self.width, self.q, self.lock = width, [], threading.Lock()

    def wait(self, me, halted, say) -> bool:
        with self.lock:
            self.q.append(me)
        while not halted():
            with self.lock:
                ahead = self.q.index(me) - self.width + 1
            if ahead <= 0:
                return True
            say("", f"在排队，前面还有 {ahead} 本")
            time.sleep(1)
        return False

    def leave(self, me) -> None:
        with self.lock:
            if me in self.q:
                self.q.remove(me)


LINE = Line(int(os.environ.get("SHIYE_PARALLEL") or 1))


class Desk:
    """一个人的。home 是这个人自己的工作目录，profile 是他的小红书主页；key 都在后台的 SHIYE_ENV 里。"""

    def __init__(self, home: Path, profile: str, store: Store):
        self.store = store
        self.home, self.profile, self.agent, self.lock, self.rev = home, profile, Agent(home), threading.RLock(), 0
        for d in ("inbox", "books", "issues", "work"):
            (home / d).mkdir(parents=True, exist_ok=True)
        self.file, self.envf = home / "work" / "app.json", Path(os.environ["SHIYE_ENV"])
        self.halt = self.gone = False
        self.s = {**copy.deepcopy(FRESH), "wants": [], "feedback": [], "last_pull": None, **read_json(self.file, {})}
        if self.s["busy"]:                                  # 服务重启过，上一轮没做完
            self.s.update(busy=None, error="服务器重启过，这一步没做完。")
            self.save()

    # ---- 小工具 ----
    def save(self):
        with self.lock:
            if self.gone:
                return
            self.rev += 1
            write_json(self.file, self.s)

    @property
    def issue(self) -> Path:
        return self.home / "issues" / (self.s["date"] or "none")

    def booklist(self) -> list[dict]:
        p = self.home / "books.yaml"
        try:
            d = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else []
        except yaml.YAMLError:
            return []
        items = d.get("books") if isinstance(d, dict) else d
        return [{"title": b} if isinstance(b, str) else b for b in items or []]

    def write_booklist(self, books: list[dict]) -> None:
        (self.home / "books.yaml").write_text(yaml.safe_dump({"books": books}, allow_unicode=True, sort_keys=False), encoding="utf-8")

    def selection(self) -> dict:
        return read_json(self.issue / "selection.json", {"issue": {"date": self.s["date"]}, "pieces": []})

    def notes(self) -> list[dict]:
        return self.store.notes(self.home.name)

    def fresh(self) -> list[dict]:
        """这一期新存的：以前哪一期都没用过的。不看时间，小红书只给发布时间，不给收藏时间。"""
        return [n for n in self.notes() if n["issue"] in (None, self.s["date"])]

    def past(self) -> list[dict]:
        """以前做过的每一期：第几期、刊名、选过哪些章。"""
        out = []
        for d in reversed(self.finished()):
            if d["date"] == self.s["date"]:
                continue
            issue = self.home / "issues" / d["date"]
            books = engine.load_books(issue)
            pieces = [(books[p["book"]]["title"], p["chapter"], translate.selected(p, books[p["book"]])[0]["title"]) for p in read_json(issue / "selection.json", {"pieces": []})["pieces"] if p["book"] in books]
            out.append({**d, "pieces": pieces})
        return out

    def tool(self, *args: str, timeout: int = 3600) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, *args], cwd=self.home, env={**os.environ, "SHIYE_HOME": str(self.home), "XHS_PROFILE": self.profile}, capture_output=True, text=True, timeout=timeout)

    # ---- 给前端看的全部状态 ----
    def view(self) -> dict:
        with self.lock:
            s, issue, fresh, done = self.s, self.issue, self.fresh(), self.finished()
            cover = read_json(issue / "cover.json", {})
            mine = next((d for d in done if d["date"] == s["date"]), None)
            return {
                "rev": self.rev,
                "issue": {
                    "no": sum(d["date"] != s["date"] for d in done) + 1, "date": s["date"], "private": s["error"] == PRIVATE, "stage": s["stage"], "busy": s["busy"], "error": s["error"], "talk": s["talk"], "wants": s["wants"], "lastPull": s["last_pull"],
                    "notes": [{"title": n.get("title") or "（无题）", "text": re.sub(r"\s+", " ", n.get("note") or n["text"])[:120]} for n in fresh[:12]],
                    "total": len(fresh),
                    "themes": [t for t in read_json(self.home / "work" / "themes.json", []) if isinstance(t, list) and len(t) == 2],
                    "books": [self.book_view(b) for b in self.booklist()] if s["stage"] != "material" else [],
                    "pieces": self.pieces_view(cover) if s["stage"] in STAGES[2:] else [],
                    "steps": [{"name": n, "note": t, "state": "ok" if i < s["step"] else "now" if i == s["step"] and s["busy"] else "wait"} for i, (n, t, _) in enumerate(STEPS)],
                    "name": cover.get("title") or "", "names": list(dict.fromkeys([x for x in [cover.get("title"), *cover.get("candidates", [])] if x])),
                    "paper": cover.get("paper") or "#F3EEE2", "report": [str(x) for x in read_json(issue / "交付.json", [])][:5],
                    "pages": mine and mine["pages"], "cost": s["cost"],
                },
                "done": done,
            }

    def book_view(self, b: dict) -> dict:
        have = Path(b["file"]).expanduser() if b.get("file") else None
        if have and not have.is_absolute():
            have = self.home / have
        have = have if have and have.exists() else engine.find_local_book(b, [self.home / "books"])
        return {"key": b["title"], "title": b["title"], "author": b.get("author") or "", "why": b.get("why_saved") or "", "src": b.get("from") or "",
                "have": ("书库里有" if b.get("rights") == "licensed" else "有电子书") if have else "", "off": b["title"] in self.s["books_off"]}

    def pieces_view(self, cover: dict) -> list[dict]:
        books, out, layers = engine.load_books(self.issue), [], cover.get("layers") or ["#1F4E5F", "#D1495B", "#5B3A6B", "#2C7A6B", "#B9421F", "#7A5C1E"]
        for i, p in enumerate(self.selection()["pieces"]):
            book = books.get(p.get("book"))
            if not book:
                continue
            opts = []
            for o in [p, *(p.get("alternates") or [])]:
                try:
                    ch, pages = translate.selected({**o, "book": p["book"]}, book)[0], engine.piece_size({**o, "book": p["book"]}, book)[2]
                except (StopIteration, KeyError, TypeError, IndexError):
                    continue
                opts.append({"title": o.get("title") or ch["title"], "pages": pages, "why": o.get("context") or ""})
            if opts:
                out.append({"key": p["book"], "book": book.get("display_title") or book["title"], "author": book.get("author") or "", "pick": 0, "options": opts,
                            "color": layers[i % len(layers)], "off": p["book"] in self.s["pieces_off"]})
        return out

    def finished(self) -> list[dict]:
        out = []
        for d in sorted((self.home / "issues").glob("20??-??-??")):
            meta = read_json(self.home / "web" / "issues" / d.name / "issue.json", None)
            if meta and self.pdf(d.name):
                out.append({"no": len(out) + 1, "date": d.name, "name": meta["name"], "pages": meta["pages"], "n": len(meta["pieces"])})
        return out[::-1]

    def pdf(self, date: str) -> Path | None:
        d = self.home / "issues" / date
        name = read_json(d / "cover.json", {}).get("title") or engine.CONFIG["name"]
        p = d / f"{name}-{date}.pdf"
        return p if p.exists() else None

    # ---- 动作：改文件的，立刻做完 ----
    def do(self, name: str, a: dict) -> None:
        fn = getattr(self, "do_" + name, None)
        if not fn:
            raise Oops("没有这个动作")
        with self.lock:
            if self.s["busy"] and name not in ("want", "unwant", "stop"):
                raise Oops("正在做，等这一步停下来再改")
            fn(**a)
            self.save()

    def do_want(self, text: str):
        self.s["wants"].insert(0, {"id": max([w["id"] for w in self.s["wants"]], default=0) + 1, "text": text.strip()[:2000]})

    def do_unwant(self, id: int):
        self.s["wants"] = [w for w in self.s["wants"] if w["id"] != id]

    def do_book(self, key: str, off: bool):
        self.s["books_off"] = [x for x in self.s["books_off"] if x != key] + ([key] if off else [])

    def do_add(self, title: str):
        t, *rest = re.sub(r"[《》]", " ", title).split(maxsplit=1) or [""]
        if not t:
            raise Oops("写一下书名")
        books = self.booklist()
        if all(b["title"] != t for b in books):
            self.write_booklist(books + [{"title": t, **({"author": rest[0].strip()} if rest else {}), "why_saved": "你点名要读的"}])

    def do_drop(self, key: str, off: bool):
        self.s["pieces_off"] = [x for x in self.s["pieces_off"] if x != key] + ([key] if off else [])

    def do_up(self, key: str):
        sel = self.selection()
        ps = sel["pieces"]
        i = next((i for i, p in enumerate(ps) if p["book"] == key), 0)
        if i:
            ps[i - 1], ps[i] = ps[i], ps[i - 1]
            write_json(self.issue / "selection.json", sel)

    def do_pick(self, key: str, i: int):
        """把第 i 个备选换上来，原来的连同写好的导语、脚注一起退成备选，换回来时还在。"""
        sel, fields = self.selection(), ("chapter", "excerpt", "title", "context", "intro", "notes", "label")
        p = next((p for p in sel["pieces"] if p["book"] == key), None)
        alts = (p or {}).get("alternates") or []
        if not 1 <= i <= len(alts):
            return
        old, new = {k: p[k] for k in fields if k in p}, alts[i - 1]
        for k in fields:
            p.pop(k, None)
        p.update({k: new[k] for k in fields if k in new})
        alts[i - 1] = old
        write_json(self.issue / "selection.json", sel)

    def do_after(self, text: str):
        self.s["feedback"].append({"date": self.s["date"], "text": text.strip()[:4000]})

    def upload(self, kind: str, name: str, data: bytes, key: str = "") -> None:
        ext = Path(name).suffix.lower()
        if ext not in UPLOAD.get(kind, ()):
            raise Oops("这种文件用不了，换 " + "、".join(x[1:].upper() for x in UPLOAD.get(kind, ("",))))
        stem = re.sub(r"[\\/\x00-\x1f<>:|?*\"]+", " ", key or Path(name).stem).strip(" .")[:80] or "未命名"
        with self.lock:
            (self.home / kind / f"{stem}{ext}").write_bytes(data)
            self.save()

    # ---- 动作：要 agent 或脚本做一阵子的 ----
    def do_start(self):
        """材料 → 书单。先取新的收藏，再让 agent 读。"""
        day = dt.date.today()
        while (self.home / "issues" / day.isoformat() / "selection.json").exists() and day.isoformat() != self.s["date"]:
            day += dt.timedelta(days=1)                      # 不覆盖已经做过的期
        self.s.update(date=day.isoformat(), books_off=[], pieces_off=[])
        self.work("books", self.prompt_books, pull=True)

    def do_plan(self):
        self.work("plan", self.prompt_plan)

    def do_make(self):
        sel = self.selection()
        sel["pieces"] = [p for p in sel["pieces"] if p["book"] not in self.s["pieces_off"]]
        if not sel["pieces"]:
            raise Oops("一篇都没有留下")
        write_json(self.issue / "selection.json", sel)
        (self.issue / "版面微调.json").unlink(missing_ok=True)   # 篇目可能变了，让 render 重新找
        self.s.update(stage="making", step=0, pieces_off=[])
        self.work("done", self.prompt_make)

    def do_tell(self, text: str):
        text = text.strip()[:4000]
        if not text or not self.s["session"]:
            raise Oops("还没开始做这一期")
        self.s["talk"].append({"me": True, "text": text})
        self.work(self.s["stage"], lambda: f"用户在 app 里说：\n{text}\n\n{self.edits()}照这句话改好对应的文件。现在停在「{self.stage_cn()}」这一步，改完还停在这里，不往后做。"
                  + ("改了会影响成品的东西，就重新 render、check、web。" if self.s["stage"] == "done" else "改了篇目就重跑 plan。" if self.s["stage"] == "plan" else ""))

    def do_name(self, name: str):
        self.do_tell(f"刊名换成「{name}」，封面跟着重排。")

    def do_retry(self):
        nxt = self.s.get("target") or "books"
        self.s["error"] = None
        self.work(nxt, {"books": self.prompt_books, "plan": self.prompt_plan, "done": self.prompt_make}[nxt], pull=nxt == "books" and not self.s["session"], again=True)

    def do_stop(self):
        self.halt = True
        self.agent.stop()

    def do_back(self, stage: str):
        if stage in STAGES and stage != "making" and STAGES.index(stage) < STAGES.index(self.s["stage"]):
            self.s.update(stage=stage, error=None)

    def do_next(self):
        if self.s["stage"] == "done":
            self.s.update(copy.deepcopy(FRESH), wants=[])

    # ---- 每一步交代给 agent 的话 ----
    def stage_cn(self) -> str:
        return {"material": "材料", "books": "书单", "plan": "方案", "making": "做书", "done": "成书"}[self.s["stage"]]

    def edits(self) -> str:
        """用户在 app 里直接点的改动，说给 agent 听，免得它按旧的来。"""
        out = []
        if self.s["books_off"]:
            out.append("书单里不要的：" + "、".join(self.s["books_off"]))
        if self.s["pieces_off"]:
            out.append("方案里去掉的（按 book）：" + "、".join(self.s["pieces_off"]))
        return ("用户在 app 里点过：" + "；".join(out) + "。文件可能也被 app 改过，先重读再动。\n\n") if out else "文件可能被 app 改过，先重读再动。\n\n"

    def prompt_books(self) -> str:
        wants = "\n".join("- " + w["text"] for w in self.s["wants"]) or "（没有写）"
        said = "\n".join(f"- {f['date']}：{f['text']}" for f in self.s["feedback"]) or "（没有）"
        past, fresh = self.past(), self.fresh()
        with (self.home / "work" / "new.jsonl").open("w", encoding="utf-8") as f:
            f.writelines(json.dumps(n, ensure_ascii=False) + "\n" for n in fresh)
        before = "".join(f"\n- 第 {d['no']} 期《{d['name']}》：" + "；".join(f"《{b}》的「{t}」" for b, _, t in d["pieces"]) for d in past)
        return (f"开始第 {len(past) + 1} 期，日期 {self.s['date']}。"
                + (f"上一期以后新存的 {len(fresh)} 条在 work/new.jsonl，这一期从它们里面找书；全部笔记在 work/notes.jsonl，只用来了解这个人。\n\n以前做过的，选过的章不再选，书也尽量换新的：{before}" if past else "笔记已经拉好，在 work/notes-digest.md 和 work/notes.jsonl。")
                + f"\n\n用户这一期点名想读的：\n{wants}\n\n用户拿到前几期纸书以后的意见（还没记进 reader.md 的记进去）：\n{said}\n\n"
                "这一轮做第 1 步的第 2、3 条和第 2 步的第 1、2 条：读笔记，更新 reader.md，写 work/themes.json 和 books.yaml，把书库里有的书取来。先不 prepare、不选篇，写好书单就停。")

    def prompt_plan(self) -> str:
        return (f"{self.edits()}用户看过书单了，用留下的书出方案。做第 2 步的第 3 到第 6 条：`prepare books.yaml --issue {self.s['date']}`（不要的书先从 books.yaml 里删掉），选篇，写导语和 alternates，"
                f"写进 issues/{self.s['date']}/selection.json，跑 `plan {self.s['date']}`。做到方案就停，不翻译、不做封面、不排版。")

    def prompt_make(self) -> str:
        d = self.s["date"]
        return (f"{self.edits()}用户点头了，按 issues/{d}/selection.json 现在的篇目做书，换过章、缺导语或脚注的先补上。做第 3 步和第 4 步的第 1、2 条，封面走程序线。"
                f"最后跑 `web --issue {d}`，写好「交付.json」。PDF 排好、检查过、每页的图存好才算完。")

    # ---- 后台跑 ----
    def work(self, target: str, prompt, pull: bool = False, again: bool = False) -> None:
        self.halt = False
        self.s.update(busy="正在开始", error=None, target=target)
        threading.Thread(target=self._work, args=(target, prompt, pull, again), daemon=True).start()

    def _work(self, target, prompt, pull, again):
        try:
            if pull:
                self.progress("", "正在取你的收藏")
                self.pull()
                self.s["last_pull"] = dt.datetime.now().astimezone().isoformat(timespec="minutes")
                if not self.fresh() and not self.s["wants"]:
                    raise Oops("上一期之后还没有新的收藏。再攒一攒，或者写一句想读什么。")
            if self.halt:
                raise Oops("停下来了。")
            text = prompt()
            if again:
                text = "上一轮没做完就停了，先看看已经做到哪里，接着做，不重做已经好的。\n\n" + text
            if not LINE.wait(self, lambda: self.halt, self.progress):
                raise Oops("停下来了。")
            self.progress("", "正在读笔记" if target == "books" else "正在开始")
            r = self.agent.run(text, self.s["session"], self.mcp(), self.progress)
            with self.lock:
                self.s["session"], self.s["cost"] = r["session"], r["cost"] or self.s["cost"]
                if self.halt:
                    raise Oops("停下来了。")
                if not r["ok"]:
                    raise Oops("Claude 停下来了：" + (r["text"][:300] or "没有说原因"))
                self.arrived(target)
                self.s["stage"] = target
                if r["text"]:
                    self.s["talk"].append({"text": r["text"]})
                if target == "books":
                    self.s["feedback"] = []
        except Oops as e:
            self.s["error"] = str(e)
        except Exception as e:  # noqa: BLE001  后台线程里的错都要让用户看得见
            print(f"work {target}: {type(e).__name__}: {e}", file=sys.stderr)
            self.s["error"] = "出了点问题，这一步没做完。"
        finally:
            LINE.leave(self)
            self.s["busy"] = None
            self.save()

    def arrived(self, target: str) -> None:
        """agent 说做完了，再看一眼东西在不在。"""
        if target == "books" and not self.booklist():
            raise Oops("书单没有写出来")
        if target in ("plan", "done"):
            books = engine.load_books(self.issue)
            sel = self.selection()
            bad = engine.select.validate(sel, books, self.issue) if sel["pieces"] else ["还没有篇目"]
            if bad:
                raise Oops("方案还有问题：" + bad[0])
            had = {(b, c): d["no"] for d in self.past() for b, c, _ in d["pieces"]}
            for p in sel["pieces"]:
                for o in [p, *(p.get("alternates") or [])]:
                    if n := had.get((books[p["book"]]["title"], o["chapter"])):
                        raise Oops(f"《{books[p['book']]['title']}》的这一章第 {n} 期印过了")
        if target == "done" and not any(d["date"] == self.s["date"] for d in self.finished()):
            raise Oops("书还没有排出来")
        if target == "done":                                # 这一期看过的笔记，下一期不再当新的
            self.store.use(self.home.name, self.s["date"])

    def pull(self) -> None:
        given = self.home / "inbox" / ".favs.jsonl"         # 后台手工放的收藏列表，TikHub 取不到时用
        r = self.tool(str(ROOT / "adapters" / "xiaohongshu" / "pull.py"), *(["--favs", str(given)] if given.exists() else []), "--max", "50", "--inbox", str(self.home / "inbox"), "--delete-after")
        self.keep()                                         # 半路断了，已经转好的也先收进来
        if r.returncode == 3:
            raise Oops(PRIVATE)
        if r.returncode:                                    # 欠费、限流、断网：用户管不了，细节只进后台日志
            print(f"取收藏 {self.home.name}：{(r.stderr or r.stdout).strip()[-400:]}", file=sys.stderr)
            raise Oops("收藏暂时没取下来，过一会儿再试。")
        given.unlink(missing_ok=True)

    def keep(self) -> None:
        """转好的文字收进数据库，再导出给 agent 看的 work/notes.jsonl 和摘要。inbox 里的 jsonl 留着，取收藏时靠它知道哪些取过。"""
        rows = [json.loads(x) for p in sorted((self.home / "inbox").glob("xiaohongshu-*.jsonl")) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
        have = {n["id"] for n in self.notes()}
        self.store.add(self.home.name, [r for r in rows if r["id"] not in have])
        inbox.write(self.notes(), self.home / "work")

    def close(self) -> None:
        """这个人要删掉全部东西：停下手里的活，之后不再写盘。"""
        self.halt = self.gone = True
        self.agent.stop()
        for _ in range(100):
            if not self.s["busy"]:
                break
            time.sleep(0.1)

    def progress(self, _tool: str, say: str) -> None:
        with self.lock:
            for i, (_, _, keys) in enumerate(STEPS):
                if self.s["stage"] == "making" and any(say.startswith(k) for k in keys):
                    self.s["step"] = max(self.s["step"], i)
            if say != self.s["busy"]:
                self.s["busy"] = say
                self.save()

    def mcp(self) -> Path | None:
        """书库接上了就给 agent 一份 MCP 配置。放在工作目录外面，agent 读不到里面的 key。"""
        v = env.read(self.envf)
        if not v.get("BOOKS_MCP_URL"):
            return None
        p = Path.home() / ".config" / "shiye" / "mcp.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            auth = {"headers": {"Authorization": f"Bearer {v['BOOKS_MCP_KEY']}"}} if v.get("BOOKS_MCP_KEY") else {}      # 有的书库不要 key
            json.dump({"mcpServers": {"books": {"type": "http", "url": v["BOOKS_MCP_URL"], **auth}}}, f)
        return p
