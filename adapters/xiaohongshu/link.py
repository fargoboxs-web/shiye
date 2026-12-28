"""从用户粘进来的东西里认出是谁的小红书主页。粘的可能是网址、24 位 ID，也可能是 App「分享」复制出来的一整段话。"""
from __future__ import annotations

import re


def who(text: str) -> dict | None:
    """返回给 TikHub 的参数：{"user_id": …}；短链里看不出 ID，就原样交给它认：{"share_text": …}。认不出返回 None。"""
    text = text.strip()
    if m := re.search(r"user/profile/([0-9a-f]{24})(?![0-9a-f])", text) or re.fullmatch(r"([0-9a-f]{24})", text):
        return {"user_id": m[1]}
    if m := re.search(r"https?://xhslink\.(?:com|cn)/[\w/.-]+", text):
        return {"share_text": m[0].rstrip(".")}
    return None
