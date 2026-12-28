"""备用：TikHub 的收藏接口坏了，就用 Apify 拿收藏列表（toolzerhub/rednote-xiaohongshu-favorites-scraper）。只拿列表，转文字还走 Get笔记。

按条收费，50 条约 0.2 美元；免费账号这个 Actor 累计只给 25 条，到顶会静默停下。凭证只从环境变量 APIFY_TOKEN 读，不打印。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request

from link import user_id, who

API = "https://api.apify.com/v2"
ACTOR = "toolzerhub~rednote-xiaohongshu-favorites-scraper"


def call(path: str, body: dict | None = None):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {os.environ['APIFY_TOKEN']}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r)


def favorites(profile: str, limit: int) -> list[dict]:
    """和 tikhub.favorites 返回一样的形状。"""
    uid = user_id(who(profile) or {})
    if not uid:
        sys.exit("认不出这个小红书主页")
    run = call(f"/acts/{ACTOR}/runs?waitForFinish=60", {"profile_id_or_url": uid, "maxItems": limit})["data"]
    for _ in range(15):
        if run["status"] not in ("READY", "RUNNING"):
            break
        run = call(f"/actor-runs/{run['id']}?waitForFinish=60")["data"]
    if run["status"] != "SUCCEEDED":
        sys.exit(f"Apify 没跑成：{run['status']} {run.get('statusMessage') or ''}")
    if "limit" in (run.get("statusMessage") or "").lower():
        print(f"⚠ Apify 额度到顶：{run['statusMessage']}", file=sys.stderr)
    items = call(f"/datasets/{run['defaultDatasetId']}/items?clean=1")
    return [{"id": x["id"], "type": "video" if x.get("type") == "video" else "post", "display_title": x.get("title") or x.get("display_title") or "",
             "xsec_token": x.get("xsec_token"), "author": (x.get("user") or {}).get("nickname"), "published": x.get("time") or x.get("create_time"), "fav_rank": i}
            for i, x in enumerate((x for x in items if x.get("id")), 1)]
