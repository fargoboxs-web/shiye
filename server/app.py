"""拾页的后端：REST 接口。前端是 app/ 里的静态文件，放在哪里都行；这里顺手也把它端出来，一台机器就能用。

  python3 run.py serve [--port 8787]        # 只听本机；对外交给 Tailscale 或反向代理

很多人用：每人一把钥匙、一个工作目录（people.py）。做一期要花钱，所以开新的要带邀请码：链接 /?i=<码>，用户只管点开。
码是 ~/.config/shiye/env（或 SHIYE_ENV 指的文件）里的 SHIYE_INVITE，第一次启动自动生成；最多开几个人是 SHIYE_LIMIT，默认 20。
"""
from __future__ import annotations

import hmac
import os
import re
import secrets
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import env
from .desk import ROOT, Desk, Oops
from .people import People

MAX_UPLOAD = 80 * 1024 * 1024
DAYS = 180
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def create(home: Path) -> FastAPI:
    envf = Path(os.environ.setdefault("SHIYE_ENV", str(Path.home() / ".config" / "shiye" / "env")))
    vals = env.read(envf)
    invite = vals.get("SHIYE_INVITE")
    if not invite:
        invite = secrets.token_urlsafe(9)
        env.write(envf, {"SHIYE_INVITE": invite})
    people, app, fails = People(home, int(vals.get("SHIYE_LIMIT") or 20)), FastAPI(docs_url=None, redoc_url=None, openapi_url=None), []

    def me(req: Request) -> Desk:
        return req.state.desk

    def keep(req: Request, token: str) -> JSONResponse:
        r = JSONResponse({"ok": True})
        r.set_cookie("shiye", token, max_age=DAYS * 86400, httponly=True, samesite="lax", secure=req.headers.get("x-forwarded-proto", req.url.scheme) == "https")
        return r

    def miss() -> None:
        """邀请码、钥匙猜错的次数，全站一起数。"""
        now = time.time()
        fails[:] = [t for t in fails if now - t < 300] + [now]

    def locked() -> bool:
        return sum(time.time() - t < 300 for t in fails) >= 30

    @app.middleware("http")
    async def guard(req: Request, call_next):
        path = req.url.path
        if path.startswith(("/api/", "/pages/")) and path not in ("/api/begin", "/api/enter"):
            req.state.desk = await run_in_threadpool(people.desk, req.cookies.get("shiye"))
            if not req.state.desk:
                return JSONResponse({"error": "先粘一下你的小红书主页"}, 401)
        # 写操作要带自定义头：别的网站发不出来
        if req.method == "POST" and req.headers.get("x-shiye") != "1":
            return JSONResponse({"error": "请求不对"}, 403)
        r = await call_next(req)
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; font-src https://cdn.jsdelivr.net; frame-ancestors 'none'"
        if path.startswith("/api/"):
            r.headers["Cache-Control"] = "no-store"
        return r

    @app.exception_handler(Oops)
    async def oops(_req, e: Oops):
        return JSONResponse({"error": str(e)}, 400)

    @app.post("/api/begin")
    async def begin(req: Request):
        """粘主页链接 → 开一个新的，马上开始做第一期。"""
        body = await req.json()
        if locked():
            return JSONResponse({"error": "现在人有点多，五分钟后再来"}, 429)
        if not hmac.compare_digest(str(body.get("invite", "")).encode(), invite.encode()):
            miss()
            return JSONResponse({"error": "还在小范围试用。请用别人发给你的邀请链接打开"}, 403)
        token = await run_in_threadpool(people.begin, str(body.get("link", "")))
        await run_in_threadpool(people.desk(token).do, "start", {})
        return keep(req, token)

    @app.post("/api/enter")
    async def enter(req: Request):
        """换手机：打开「我的链接」。"""
        token = str((await req.json()).get("token", ""))
        if locked() or not await run_in_threadpool(people.desk, token):
            miss()
            return JSONResponse({"error": "这个链接打不开了"}, 401)
        return keep(req, token)

    @app.post("/api/link")
    def link(req: Request):
        return {"token": req.cookies["shiye"]}

    @app.post("/api/forget")
    def forget(req: Request):
        people.forget(req.cookies["shiye"])
        r = JSONResponse({"ok": True})
        r.delete_cookie("shiye")
        return r

    @app.get("/api/state")
    def state(req: Request, rev: int = -1):
        desk = me(req)
        return {"rev": rev, "same": True} if rev == desk.rev else desk.view()

    @app.post("/api/do/{name}")
    async def do(name: str, req: Request):
        args, desk = await req.json(), me(req)
        try:
            await run_in_threadpool(desk.do, name, args)
        except TypeError as e:
            raise Oops("少了点东西，再试一次") from e
        return await run_in_threadpool(desk.view)

    @app.post("/api/upload/{kind}")
    async def upload(kind: str, name: str, req: Request, key: str = ""):
        data, desk = bytearray(), me(req)
        async for part in req.stream():
            data += part
            if len(data) > MAX_UPLOAD:
                raise Oops("文件太大了，80MB 以内")
        await run_in_threadpool(desk.upload, kind, name, bytes(data), key)
        return await run_in_threadpool(desk.view)

    @app.get("/api/pdf/{date}")
    def pdf(date: str, req: Request):
        p = me(req).pdf(date) if DATE.fullmatch(date) else None
        return FileResponse(p, filename=p.name, media_type="application/pdf") if p else JSONResponse({"error": "没有这一期"}, 404)

    @app.get("/pages/{date}/{file}")
    def page(date: str, file: str, req: Request):
        p = me(req).home / "web" / "issues" / date / file
        if not (DATE.fullmatch(date) and re.fullmatch(r"p\d{3}\.webp", file) and p.exists()):
            return JSONResponse({"error": "没有这一页"}, 404)
        return FileResponse(p, media_type="image/webp", headers={"Cache-Control": "private, no-cache"})

    app.mount("/", StaticFiles(directory=ROOT / "app", html=True))
    return app
