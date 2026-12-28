"""拾页的后端：REST 接口。前端是 app/ 里的静态文件，放在哪里都行；这里顺手也把它端出来，一台机器就能用。

  python3 run.py serve [--port 8787]        # 只听本机；对外交给 Tailscale 或反向代理

登录口令是 ~/.config/shiye/env（或 SHIYE_ENV 指的文件）里的 SHIYE_APP_KEY，第一次启动自动生成。
"""
from __future__ import annotations

import hashlib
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

MAX_UPLOAD = 80 * 1024 * 1024
DAYS = 180
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def create(home: Path) -> FastAPI:
    envf = Path(os.environ.get("SHIYE_ENV") or home / ".env")
    key = env.read(envf).get("SHIYE_APP_KEY")
    if not key:
        key = secrets.token_urlsafe(12)
        env.write(envf, {"SHIYE_APP_KEY": key})
    desk, app, fails = Desk(home), FastAPI(docs_url=None, redoc_url=None, openapi_url=None), []

    def sign(until: str) -> str:
        return hmac.new(key.encode(), until.encode(), hashlib.sha256).hexdigest()

    def signed_in(req: Request) -> bool:
        until, _, sig = (req.cookies.get("shiye") or "").partition(".")
        return until.isdigit() and hmac.compare_digest(sig, sign(until)) and int(until) > time.time()

    @app.middleware("http")
    async def guard(req: Request, call_next):
        path = req.url.path
        if path.startswith(("/api/", "/pages/")) and path != "/api/login" and not signed_in(req):
            return JSONResponse({"error": "要先登录"}, 401)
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

    @app.post("/api/login")
    async def login(req: Request):
        now = time.time()
        fails[:] = [t for t in fails if now - t < 300]
        if len(fails) >= 10:
            return JSONResponse({"error": "试得太多了，五分钟后再来"}, 429)
        body = await req.json()
        if not hmac.compare_digest(str(body.get("key", "")).strip().encode(), key.encode()):
            fails.append(now)
            return JSONResponse({"error": "口令不对"}, 401)
        until = str(int(now + DAYS * 86400))
        r = JSONResponse({"ok": True})
        r.set_cookie("shiye", f"{until}.{sign(until)}", max_age=DAYS * 86400, httponly=True, samesite="strict", secure=req.headers.get("x-forwarded-proto", req.url.scheme) == "https")
        return r

    @app.get("/api/state")
    def state(rev: int = -1):
        return {"rev": rev, "same": True} if rev == desk.rev else desk.view()

    @app.post("/api/do/{name}")
    async def do(name: str, req: Request):
        args = await req.json()
        try:
            await run_in_threadpool(desk.do, name, args)
        except TypeError as e:
            raise Oops("少了点东西，再试一次") from e
        return await run_in_threadpool(desk.view)

    @app.post("/api/upload/{kind}")
    async def upload(kind: str, name: str, req: Request, key: str = ""):
        data = bytearray()
        async for part in req.stream():
            data += part
            if len(data) > MAX_UPLOAD:
                raise Oops("文件太大了，80MB 以内")
        await run_in_threadpool(desk.upload, kind, name, bytes(data), key)
        return await run_in_threadpool(desk.view)

    @app.get("/api/pdf/{date}")
    def pdf(date: str):
        p = desk.pdf(date) if DATE.fullmatch(date) else None
        return FileResponse(p, filename=p.name, media_type="application/pdf") if p else JSONResponse({"error": "没有这一期"}, 404)

    @app.get("/pages/{date}/{file}")
    def page(date: str, file: str):
        p = home / "web" / "issues" / date / file
        if not (DATE.fullmatch(date) and re.fullmatch(r"p\d{3}\.webp", file) and p.exists()):
            return JSONResponse({"error": "没有这一页"}, 404)
        return FileResponse(p, media_type="image/webp", headers={"Cache-Control": "private, no-cache"})

    app.mount("/", StaticFiles(directory=ROOT / "app", html=True))
    return app
