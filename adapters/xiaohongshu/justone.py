"""备用：TikHub 的收藏接口坏了，就用 Just One API 拿收藏列表。只拿列表，转文字还走 Get笔记。

接口：/api/xiaohongshu/get-user-faved-note-list/v1（https://docs.justoneapi.com/en/api/xiaohongshu-rednote/user-favorited-notes-v1）。
第一页、后面每页、空的、没公开的都扣费，所以只在 TikHub 不行时才用。
它要求把 token 放在网址参数里：出错时只打印它回的 code 和说明，不打印网址。凭证只从环境变量 JUSTONE_API_TOKEN 读。
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
import urllib.request

from link import user_id

API = "https://api.justoneapi.com/api/xiaohongshu/get-user-faved-note-list/v1"


def page(user: dict, cursor: str) -> dict:
    """和 tikhub.page 返回一样的形状：{notes, cursor, has_more}。"""
    uid = user_id(user)
    if not uid:
        sys.exit("认不出这个小红书主页")
    q = urllib.parse.urlencode({"token": os.environ["JUSTONE_API_TOKEN"], "userId": uid, **({"lastCursor": cursor} if cursor else {})})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{API}?{q}", headers={"User-Agent": "curl/8.5.0"}), timeout=120) as r:
                d = json.load(r)
            if d.get("code") == 0:
                return d.get("data") or {}
            err = f"{d.get('code')} {str(d.get('message') or '')[:200]}"
            if d.get("code") not in (301, 302, 500):       # 没抓到、太快、它自己出错，才值得再试
                sys.exit(f"Just One API 拒绝：{err}")
        except urllib.error.HTTPError as e:
            err = str(e.code)
        except Exception as e:  # noqa: BLE001
            err = type(e).__name__
        print(f"  Just One API 第 {attempt + 1} 次失败：{err}", file=sys.stderr)
        time.sleep(3 * (attempt + 1))
    sys.exit("Just One API 连续失败，停在这里")
