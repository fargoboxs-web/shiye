"""启动 agent 做书：一期一个 Claude Code 会话（claude -p），后面的每句话都用 --resume 送回同一个会话。

这里不做任何编辑判断，只管三件事：给它划好能动的范围，把它正在做什么翻成一句话，把它最后说的话交回来。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
SECRETS = Path.home() / ".config" / "shiye"
LINKS = SECRETS / "given"           # 每人一个文件：书库给过的下载链接，run.py fetch 只认这些
RUN = f"python3 {ROOT / 'run.py'}"
KEYS = {"SHIYE_ENV", "SHIYE_INVITE"} | {a["env"] for p in (ROOT / "adapters").glob("*/adapter.json") for a in json.loads(p.read_text(encoding="utf-8"))["ask"]}   # 不交给 agent 的
COMMANDS = ("prepare", "show", "plan", "translate", "cover-spread", "render", "covers", "check", "web", "fetch")
DOING = {"prepare": "正在拆书，看每一章的开头", "show": "正在读候选的章节", "plan": "正在估页数", "translate": "正在翻译", "cover-spread": "正在画封面",
         "render": "正在排版，要几分钟", "covers": "正在看封面", "check": "正在逐页检查", "web": "正在存每一页的图", "fetch": "正在从书库取书"}
FILES = [("reader.md", "正在记下你最近在意什么"), ("notes", "正在读笔记"), ("themes.json", "正在理你最近在意什么"), ("books.yaml", "正在写书单"), ("candidates.md", "正在挑章节"),
         ("selection.json", "正在写导语和脚注"), ("/zh/", "正在翻译"), ("cover.json", "正在定刊名"), ("封面", "正在画封面"), ("封底", "正在画封面"), ("检查报告", "正在看检查结果"), (".webp", "正在翻看排好的书页")]


def claude() -> str:
    """常驻服务的 PATH 往往没有 ~/.local/bin，官方安装脚本偏偏装在那里。"""
    return os.environ.get("SHIYE_CLAUDE") or shutil.which("claude") or str(Path.home() / ".local" / "bin" / "claude")


def links(x) -> list[str]:
    """书库工具返回里的 https 链接。返回可能是文字，也可能是文字里再包一层 JSON。"""
    if isinstance(x, dict):
        return [u for v in x.values() for u in links(v)]
    if isinstance(x, list):
        return [u for v in x for u in links(v)]
    if not isinstance(x, str):
        return []
    try:
        inner = json.loads(x)
    except ValueError:
        inner = None
    return links(inner) if isinstance(inner, (dict, list)) else re.findall(r"https://[^\s\"'<>)\\]+", x)


def doing(tool: str, inp: dict) -> str | None:
    if tool == "Bash":
        m = re.search(r"run\.py\s+([\w-]+)", inp.get("command", ""))
        return DOING.get(m[1]) if m else None
    if "search_books" in tool or "get_book" in tool:
        return "正在书库里找书"
    path = str(inp.get("file_path", ""))
    return next((say for key, say in FILES if key in path), None)


def command(home: Path, session: str | None, mcp: Path | None, rules: str) -> list[str]:
    allow = [f"Bash({RUN} {c} *)" for c in COMMANDS] + [f"Bash({RUN} {c})" for c in COMMANDS]
    allow += [f"Read(/{ROOT}/**)", "Read(./**)", "Edit(./**)"]        # Grep、Glob 跟着 Read 的范围走，不单独放行
    deny = ["Read(./.env*)", "Edit(./.env*)", f"Edit(/{ROOT}/**)", "Edit(./inbox/**)", "Edit(./work/app.json)", "Edit(./work/used.json)", "Edit(./.claude/**)", "Edit(./.mcp.json)", "Edit(./CLAUDE.md)", "Bash(*config/shiye*)", f"Read(/{SECRETS}/**)", "WebFetch", "WebSearch"]
    cmd = [claude(), "-p", "--output-format", "stream-json", "--verbose", "--permission-mode", "dontAsk", "--permission-prompts", "none",
           "--tools", "Bash,Read,Edit,Write,Glob,Grep", "--strict-mcp-config", "--setting-sources", "user", "--add-dir", str(ROOT), "--append-system-prompt", rules]
    if mcp:
        cmd += ["--mcp-config", str(mcp)]
        allow.append("mcp__books")
    if os.environ.get("SHIYE_MODEL"):
        cmd += ["--model", os.environ["SHIYE_MODEL"]]
    if session:
        cmd += ["--resume", session]
    return cmd + ["--allowedTools", *allow, "--disallowedTools", *deny]


class Agent:
    """一个人一个。stop() 之后这一轮算没做完，下一句话还能接着同一个会话说。"""

    def __init__(self, home: Path):
        self.home, self.proc, self.links = home, None, LINKS / home.name
        self.transcripts = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(home.resolve()))

    def run(self, prompt: str, session: str | None, mcp: Path | None, on: Callable[[str, str], None], rules: str | None = None, events: list | None = None) -> dict:
        """on(tool, 一句话) 随时报进度。返回 {ok, text, session, cost}。rules 换掉 agent.md、events 收下原始事件，只有自检用。"""
        if rules is None:
            rules = (ROOT / "server" / "agent.md").read_text(encoding="utf-8").replace("<skill>", str(ROOT))
        env = {**{k: v for k, v in os.environ.items() if k not in KEYS}, "SHIYE_HOME": str(self.home), "SHIYE_LINKS": str(self.links), "BASH_DEFAULT_TIMEOUT_MS": "1200000", "BASH_MAX_TIMEOUT_MS": "1800000"}
        LINKS.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.links.write_text("", encoding="utf-8")
        asked: set[str] = set()
        out = {"ok": False, "text": "", "session": session, "cost": None}
        try:
            self.proc = subprocess.Popen(command(self.home, session, mcp, rules), cwd=self.home, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         text=True, encoding="utf-8", start_new_session=True)
        except FileNotFoundError:
            return {**out, "text": "找不到 Claude Code。装好它，或者用 SHIYE_CLAUDE 写明它的路径。"}
        try:
            self.proc.stdin.write(prompt)
            self.proc.stdin.close()
            for line in self.proc.stdout:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if events is not None:
                    events.append(e)
                out["session"] = e.get("session_id") or out["session"]
                if e.get("type") == "assistant":
                    for b in e["message"].get("content", []):
                        if b.get("type") == "tool_use" and b["name"].startswith("mcp__books__"):
                            asked.add(b["id"])
                        if b.get("type") == "tool_use" and (say := doing(b["name"], b.get("input") or {})):
                            on(b["name"], say)
                elif e.get("type") == "user" and isinstance(e["message"].get("content"), list):
                    for b in e["message"]["content"]:
                        if b.get("tool_use_id") in asked:
                            with self.links.open("a", encoding="utf-8") as f:
                                f.writelines(u + "\n" for u in links(b.get("content")))
                elif e.get("type") == "result":
                    out.update(ok=not e.get("is_error") and e.get("subtype") == "success", text=(e.get("result") or "").strip(), cost=e.get("total_cost_usd"))
            self.proc.wait()
        except BrokenPipeError:
            self.proc.wait()
        finally:
            self.proc = None
        return out

    def stop(self) -> None:
        if self.proc:
            os.killpg(self.proc.pid, signal.SIGINT)
