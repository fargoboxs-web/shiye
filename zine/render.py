"""第 9 步：拼装成杂志 PDF（A5）。封面封底按 cover.json 画，版式见 rules/typesetting/。

版式是中文优先的：正文宋体、首行缩进两字、小标题黑体。英文选篇必须先经过 translate 这一步。
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
from pathlib import Path

from . import translate
from .parse import CJK, inline, normalize_zh

ROOT = Path(__file__).resolve().parent.parent


_LATIN_PAREN = re.compile(r"（([^）]*[A-Za-z][^）]*)）")


# 字体组合：正文 / 标题 / 引文（题记、诗句、引子）。见 排版.md
FONT_COMBOS = {
    "A": ("SongTi", "HeiTi", "SongTi"),
    "B": ("SongTi", "HeiTi", "KaiTi"),
    "C": ("SongTi", "SongTi", "KaiTi"),
    "D": ("KaiTi", "HeiTi", "KaiTi"),
}

_CJK_LAT = re.compile(r"(?<=[\u3400-\u4dbf\u4e00-\u9fff])(?=[A-Za-z0-9])|(?<=[A-Za-z0-9])(?=[\u3400-\u4dbf\u4e00-\u9fff])")


def _spacing(html: str) -> str:
    """中西文间距：汉字和字母、数字之间留 1/4 字宽（clreq 3.2.2）。WeasyPrint 不支持 text-autospace，用定宽空盒子代替。"""
    return _CJK_LAT.sub('<span class="g"></span>', html)


def _no_stretch(html: str) -> str:
    """中文段落两端对齐时，括号里英文名的空格会被拉得很开（WeasyPrint 连 nbsp 也会拉）；换成定宽的空盒子就不会。"""
    return _LATIN_PAREN.sub(lambda m: "（" + m.group(1).replace(" ", '<span class="sp"></span>') + "）", html)


_CAPTION = re.compile(r"^(图|圖|Figure|Fig\.?)\s*[\d一二三四五六七八九十]")
_ATTRIB = re.compile(r"^[\u2014\u2500\-]{1,2}\s*")


def _norm_title(t: str) -> str:
    return re.sub(r"[\s\d０-９一二三四五六七八九十第章节.．、:：|]+", "", t)


_NUM_ITEM = re.compile(r"^\s*(?:[❶-❿①-⑩⑴-⑽]|\d{1,2}[．.、]|[（(]\d{1,2}[）)])")
_LATIN_ONLY = re.compile(r"^[A-Za-z0-9 ,.&'’:!-]+$")


def _shape(blocks: list[dict], chapter_title: str) -> list[dict]:
    """给段落定角色：开头重复的章名去掉；章首的短段当题记（后面紧跟的"——某某"或几个字的署名是出处）；
    img 块配上前后的"图 x-x"说明文字；连续的条目并成一个 list；连续的方框段（夹着的插图一起）并成一个 box。"""
    out = [dict(b) for b in blocks]
    if out and out[0]["type"] in ("p", "quote") and _norm_title(out[0]["text"]) == _norm_title(chapter_title):
        out.pop(0)
    if out and out[0]["type"] in ("p", "quote") and len(out[0]["text"]) <= 90:
        out[0]["type"] = "epi"
        if len(out) > 1 and out[1]["type"] in ("p", "quote") and (_ATTRIB.match(out[1]["text"]) or len(out[1]["text"]) <= 12):
            out[1] = {"type": "epi-by", "text": _ATTRIB.sub("", out[1]["text"])}
    shaped, i = [], 0
    while i < len(out):
        b = out[i]
        if b["type"] in ("p", "box") and _CAPTION.match(b["text"]) and i + 1 < len(out) and out[i + 1]["type"] == "img":
            shaped.append({**out[i + 1], "caption": b["text"]}); i += 2; continue
        if b["type"] == "img" and i + 1 < len(out) and out[i + 1]["type"] in ("p", "box") and _CAPTION.match(out[i + 1]["text"]):
            shaped.append({**b, "caption": out[i + 1]["text"]}); i += 2; continue
        shaped.append(b); i += 1
    grouped, i = [], 0
    while i < len(shaped):
        b = shaped[i]
        if b["type"] == "li":
            j = i
            while j < len(shaped) and shaped[j]["type"] == "li":
                j += 1
            grouped.append({"type": "list", "items": shaped[i:j]}); i = j; continue
        if b["type"] == "box":
            j = i
            while j < len(shaped) and shaped[j]["type"] in ("box", "img"):
                j += 1
            while j - 1 > i and shaped[j - 1]["type"] == "img" and j - 2 > i and shaped[j - 2]["type"] == "img":
                j -= 1   # 方框后面连着的多张图不算方框的
            items = shaped[i:j]
            # 框标题：开头的短句；英文大写的标题行（"MY RECIPE"）后面若跟着中文标题就只留中文
            if len(items) > 1 and items[0]["type"] == "box" and _LATIN_ONLY.match(items[0]["text"]) and items[1]["type"] == "box" and len(items[1]["text"]) <= 16:
                items = items[1:]
            title = None
            if items and items[0]["type"] == "box" and len(items[0]["text"]) <= 16 and not re.search(r"[。！？；]", items[0]["text"]):
                title, items = items[0]["text"], items[1:]
            grouped.append({"type": "box", "title": title, "items": items}); i = j; continue
        grouped.append(b); i += 1
    return grouped


# 封面配色：每期换一组。cover.json 的 palette 可以是名字、序号或 {field, shapes}；没有就按 seed 轮着用。
# field 是底色，shapes 是"纸"的三种颜色。见 rules/typesetting/covers.md
# 纸色固定三样（rules/quality/验收.md C6）：墨黑 #1E1D1A（与内页同一个值）、米白 #FBF8F1、拾页红 #D94F2B；不用蓝
INK, CREAM, RED = "#1E1D1A", "#FBF8F1", "#D94F2B"
PALETTES = [
    {"name": "淡紫", "field": "#D9D4E7", "shapes": [INK, CREAM, RED], "ink": INK},
    {"name": "芥末黄", "field": "#E6B93F", "shapes": [INK, CREAM, RED], "ink": INK},
    {"name": "灰绿", "field": "#DCE5DF", "shapes": ["#1F3D2B", CREAM, RED], "ink": INK},
    {"name": "淡粉", "field": "#F0D9D0", "shapes": [INK, CREAM, RED], "ink": INK},
]
MAST_FONTS = {"kai": "KaiTi", "song": "SongTi", "hei": "HeiTi"}


def palette(seed: int, config: dict) -> dict:
    p = (config.get("cover") or {}).get("palette", config.get("palette"))
    if isinstance(p, dict):
        shapes = list(p.get("shapes") or [])
        if len(shapes) < 3:
            raise ValueError("自定义调色板要给 field 和三个 shapes 颜色")
        return {"name": p.get("name", "自定义"), "field": p["field"], "shapes": shapes[:3], "ink": p.get("ink", INK)}
    if isinstance(p, str):
        for pal in PALETTES:
            if pal["name"] == p:
                return pal
        if not p.isdigit():
            raise ValueError(f"不认识的调色板 {p!r}；可用：{'、'.join(x['name'] for x in PALETTES)}，或 {{field, shapes}}")
        p = int(p)
    if isinstance(p, int):
        return PALETTES[p % len(PALETTES)]
    return PALETTES[(int(seed) - 1) % len(PALETTES)]


def _in_front_safe(x: float, y: float, pad: float = 0.0) -> bool:
    """封面右上角刊名与日期安全区（296×210 坐标系：x∈[252,288], y∈[10,100]）。"""
    return x >= 252.0 - pad and y <= 100.0 + pad


def _in_back_safe(x: float, y: float, pad: float = 0.0) -> bool:
    """封底左上角落款安全区（296×210 坐标系：x∈[8,44], y∈[10,48]）。"""
    return x <= 44.0 + pad and y <= 48.0 + pad


def _in_safe_zone(x: float, y: float, pad: float = 0.0) -> bool:
    """296×210 跨页双文字安全区（同时避开封底左上落款与封面右上刊名日期）。"""
    return _in_front_safe(x, y, pad) or _in_back_safe(x, y, pad)


def _in_spine_band(x: float, pad: float = 0.0) -> bool:
    """书脊带（296×210 坐标系：x∈[140,156]）：主体可跨过，关键小物件不落在此处。"""
    return 140.0 - pad <= x <= 156.0 + pad


def _smooth_path(pts: list[tuple[float, float]]) -> str:
    """把采样点转成平滑的二次贝塞尔 SVG path（中点插值，无尖角折线）。"""
    if len(pts) < 2:
        return ""
    if len(pts) == 2:
        return f"M{pts[0][0]:.2f} {pts[0][1]:.2f}L{pts[1][0]:.2f} {pts[1][1]:.2f}"
    cmds = [f"M{pts[0][0]:.2f} {pts[0][1]:.2f}"]
    mx0 = (pts[0][0] + pts[1][0]) * 0.5
    my0 = (pts[0][1] + pts[1][1]) * 0.5
    cmds.append(f"L{mx0:.2f} {my0:.2f}")
    for i in range(1, len(pts) - 1):
        cx, cy = pts[i]
        mx = (cx + pts[i + 1][0]) * 0.5
        my = (cy + pts[i + 1][1]) * 0.5
        cmds.append(f"Q{cx:.2f} {cy:.2f} {mx:.2f} {my:.2f}")
    cmds.append(f"L{pts[-1][0]:.2f} {pts[-1][1]:.2f}")
    return "".join(cmds)


def _curve_seg(x0: float, y0: float, x1: float, y1: float, bend: float) -> str:
    """带轻微有机弯曲的二次贝塞尔线段。"""
    dx, dy = x1 - x0, y1 - y0
    mx, my = (x0 + x1) * 0.5 - dy * bend, (y0 + y1) * 0.5 + dx * bend
    return f"M{x0:.2f} {y0:.2f}Q{mx:.2f} {my:.2f} {x1:.2f} {y1:.2f}"


def _art_branch(rnd, sh: list[str]) -> list[str]:
    """branch（296×210 整幅跨页非镜像）：控制论树状分岔（L-system / 递归分支）。
    从封底左下扎根，主干携底层米白潜在可能性枝桠向右上方生长并优雅越过书脊（x=148），
    进入封面后深墨主冠在下半部舒展收束；唯一一条拾页红主枝在封面侧枢纽（远离书脊带）
    沿主干切线顺势加速破冠而出，以舒展单向弧伸入封面中上部开阔空白「余地」。"""
    ink, cream, red = sh[0], sh[1], sh[2]
    ghost_parts: list[str] = []
    ink_parts: list[str] = []
    node_parts: list[str] = []
    red_parts: list[str] = []

    # 1. 规划从封底左下越过书脊到封面中下的有机主干脊梁（确保节点均不在书脊带 x∈[140,156]）
    x_root = rnd.uniform(14.0, 32.0)
    y_root = rnd.uniform(180.0, 196.0)
    arch = rnd.uniform(-10.0, 10.0)
    p0 = (x_root, y_root)
    p1 = (x_root + rnd.uniform(28.0, 42.0), min(192.0, max(152.0, y_root - rnd.uniform(14.0, 24.0))))
    p2 = (rnd.uniform(86.0, 106.0), min(176.0, max(130.0, p1[1] - rnd.uniform(12.0, 22.0) + arch * 0.3)))
    p3 = (rnd.uniform(124.0, 136.0), min(162.0, max(118.0, p2[1] - rnd.uniform(8.0, 18.0))))
    p4 = (rnd.uniform(162.0, 176.0), min(150.0, max(112.0, p3[1] - rnd.uniform(6.0, 15.0))))
    p5 = (rnd.uniform(196.0, 214.0), min(146.0, max(108.0, p4[1] - rnd.uniform(-2.0, 10.0))))
    trunk = [p0, p1, p2, p3, p4, p5]

    def grow(x: float, y: float, angle_deg: float, length: float, depth: int, width: float,
             color: str, target: list[str], is_ghost: bool) -> None:
        if depth <= 0 or length < 6.0:
            return
        rad = math.radians(angle_deg)
        nx = x + math.cos(rad) * length
        ny = y + math.sin(rad) * length

        # 柔和避让双文字安全区
        if _in_safe_zone(nx, ny, pad=6.0):
            if nx > 148.0:
                angle_deg += 26.0 if angle_deg > -58.0 else -24.0
            else:
                angle_deg += 26.0 if angle_deg < -80.0 else 22.0
            rad = math.radians(angle_deg)
            nx = x + math.cos(rad) * (length * 0.76)
            ny = y + math.sin(rad) * (length * 0.76)
            if _in_safe_zone(nx, ny, pad=4.0):
                return
        if nx < 6.0 or nx > 286.0 or ny < 14.0 or ny > 202.0:
            return

        bend = rnd.uniform(-0.07, 0.07)
        target.append(
            f'<path d="{_curve_seg(x, y, nx, ny, bend)}" fill="none" stroke="{color}" '
            f'stroke-width="{width:.2f}" stroke-linecap="round"/>'
        )

        if depth == 1:
            if (not is_ghost and rnd.random() < 0.36
                    and not _in_spine_band(nx, pad=2.5)
                    and not _in_safe_zone(nx, ny, pad=5.0)):
                r = rnd.uniform(0.75, 1.05)
                dot_c = cream if rnd.random() < 0.36 else ink
                node_parts.append(f'<circle cx="{nx:.2f}" cy="{ny:.2f}" r="{r:.2f}" fill="{dot_c}"/>')
            return

        left_delta = -rnd.uniform(16.0, 27.0)
        right_delta = rnd.uniform(15.0, 27.0)
        scale_l = rnd.uniform(0.74, 0.83)
        scale_r = rnd.uniform(0.72, 0.82)
        w_next = max(0.45, width * 0.72)

        grow(nx, ny, angle_deg + left_delta, length * scale_l, depth - 1, w_next, color, target, is_ghost)
        if depth >= 3 or rnd.random() < 0.78:
            grow(nx, ny, angle_deg + right_delta, length * scale_r, depth - 1, w_next, color, target, is_ghost)

    # 2. 底层米白「潜在可能性」次生主干与分岔（错位伴行跨过书脊）
    ghost_trunk = [
        (x + rnd.uniform(4.0, 7.0), min(200.0, y + rnd.uniform(5.0, 9.0)))
        for x, y in trunk
    ]
    ghost_widths = (1.85, 1.55, 1.30, 1.10, 0.90)
    for (ax, ay), (bx, by), gw in zip(ghost_trunk, ghost_trunk[1:], ghost_widths):
        ghost_parts.append(
            f'<path d="{_curve_seg(ax, ay, bx, by, rnd.uniform(-0.05, 0.05))}" fill="none" '
            f'stroke="{cream}" stroke-width="{gw:.2f}" stroke-linecap="round"/>'
        )
    grow(ghost_trunk[1][0], ghost_trunk[1][1], -48.0 + rnd.uniform(-10.0, 10.0), 30.0, 3, 1.25, cream, ghost_parts, True)
    grow(ghost_trunk[2][0], ghost_trunk[2][1], 14.0 + rnd.uniform(-8.0, 8.0), 28.0, 3, 1.15, cream, ghost_parts, True)
    grow(ghost_trunk[3][0], ghost_trunk[3][1], -36.0 + rnd.uniform(-8.0, 8.0), 26.0, 3, 1.05, cream, ghost_parts, True)
    grow(ghost_trunk[4][0], ghost_trunk[4][1], 18.0 + rnd.uniform(-8.0, 8.0), 30.0, 3, 1.10, cream, ghost_parts, True)
    grow(ghost_trunk[5][0], ghost_trunk[5][1], 6.0 + rnd.uniform(-10.0, 10.0), 26.0, 3, 0.95, cream, ghost_parts, True)

    # 3. 主体深墨跨页主干与分岔树
    trunk_widths = (2.85, 2.40, 2.00, 1.65, 1.30)
    for (ax, ay), (bx, by), tw in zip(trunk, trunk[1:], trunk_widths):
        ink_parts.append(
            f'<path d="{_curve_seg(ax, ay, bx, by, rnd.uniform(-0.05, 0.05))}" fill="none" '
            f'stroke="{ink}" stroke-width="{tw:.2f}" stroke-linecap="round"/>'
        )

    # 封底侧枝（稳住左页中下部，避开封底左上落款）
    grow(p1[0], p1[1], -64.0 + rnd.uniform(-9.0, 9.0), rnd.uniform(27.0, 35.0), 4, 1.65, ink, ink_parts, False)
    grow(p1[0], p1[1], 4.0 + rnd.uniform(-8.0, 8.0), rnd.uniform(25.0, 32.0), 3, 1.35, ink, ink_parts, False)
    grow(p2[0], p2[1], -62.0 + rnd.uniform(-10.0, 10.0), rnd.uniform(29.0, 36.0), 4, 1.55, ink, ink_parts, False)
    grow(p2[0], p2[1], 16.0 + rnd.uniform(-8.0, 8.0), rnd.uniform(24.0, 31.0), 3, 1.30, ink, ink_parts, False)
    grow(p3[0], p3[1], -96.0 + rnd.uniform(-10.0, 10.0), rnd.uniform(23.0, 30.0), 3, 1.30, ink, ink_parts, False)
    grow(p3[0], p3[1], 24.0 + rnd.uniform(-8.0, 8.0), rnd.uniform(24.0, 30.0), 3, 1.20, ink, ink_parts, False)

    # 封面侧枝（在封面下半部舒展托底，给中上部让出清澈空白「余地」）
    grow(p4[0], p4[1], 18.0 + rnd.uniform(-8.0, 9.0), rnd.uniform(28.0, 36.0), 4, 1.45, ink, ink_parts, False)
    grow(p5[0], p5[1], -4.0 + rnd.uniform(-8.0, 9.0), rnd.uniform(26.0, 34.0), 3, 1.25, ink, ink_parts, False)
    grow(p5[0], p5[1], 32.0 + rnd.uniform(-8.0, 8.0), rnd.uniform(24.0, 30.0), 3, 1.15, ink, ink_parts, False)

    # 4. Visual Incident：细红脉随主干自封底越过书脊，在封面侧枢纽顺着主干切线弧优雅上扬伸入空白「余地」
    px, py = p4
    red_vein = [(x, y + 1.35) for x, y in trunk[:5]]
    red_parts.append(
        f'<path d="{_smooth_path(red_vein)}" fill="none" stroke="{red}" stroke-width="0.92" stroke-linecap="round"/>'
    )

    # 从主干 p3→p4 的自然切线方向顺滑渐弯向上，告别生硬折角
    trunk_ang = math.degrees(math.atan2(p4[1] - p3[1], p4[0] - p3[0]))
    ang1 = trunk_ang - rnd.uniform(18.0, 25.0)
    ang2 = ang1 - rnd.uniform(11.0, 18.0)
    ang3 = ang2 + rnd.uniform(5.0, 13.0)

    seg1_len = rnd.uniform(28.0, 34.0)
    x1 = px + math.cos(math.radians(ang1)) * seg1_len
    y1 = py + math.sin(math.radians(ang1)) * seg1_len

    seg2_len = rnd.uniform(28.0, 34.0)
    x2 = x1 + math.cos(math.radians(ang2)) * seg2_len
    y2 = y1 + math.sin(math.radians(ang2)) * seg2_len
    if _in_front_safe(x2, y2, pad=12.0) or y2 < 46.0:
        x2 = min(x2, 224.0)
        y2 = max(y2, 54.0)

    seg3_len = rnd.uniform(20.0, 26.0)
    x3 = x2 + math.cos(math.radians(ang3)) * seg3_len
    y3 = y2 + math.sin(math.radians(ang3)) * seg3_len
    if _in_front_safe(x3, y3, pad=12.0) or y3 < 36.0:
        ang3 = ang2 - 14.0
        x3 = min(238.0, x2 + math.cos(math.radians(ang3)) * (seg3_len * 0.85))
        y3 = max(40.0, y2 + math.sin(math.radians(ang3)) * (seg3_len * 0.85))

    # 逐段渐细的平滑长弧（微向上弓出有机植物力学）
    red_parts.append(f'<path d="{_curve_seg(px, py, x1, y1, 0.08)}" fill="none" stroke="{red}" stroke-width="1.90" stroke-linecap="round"/>')
    red_parts.append(f'<path d="{_curve_seg(x1, y1, x2, y2, 0.05)}" fill="none" stroke="{red}" stroke-width="1.35" stroke-linecap="round"/>')
    red_parts.append(f'<path d="{_curve_seg(x2, y2, x3, y3, -0.04)}" fill="none" stroke="{red}" stroke-width="0.88" stroke-linecap="round"/>')

    # 空白区衍生两枚克制的自主细红分岔
    for bx, by, ba, bl, bw, bd in (
        (x1, y1, ang1 - rnd.uniform(22.0, 30.0), rnd.uniform(18.0, 23.0), 0.95, 0.06),
        (x2, y2, ang2 + rnd.uniform(22.0, 30.0), rnd.uniform(14.0, 18.0), 0.72, -0.05),
    ):
        ex = bx + math.cos(math.radians(ba)) * bl
        ey = by + math.sin(math.radians(ba)) * bl
        if not _in_safe_zone(ex, ey, pad=9.0) and not _in_spine_band(ex, pad=2.0) and 160.0 < ex < 242.0 and 24.0 < ey < 192.0:
            red_parts.append(f'<path d="{_curve_seg(bx, by, ex, ey, bd)}" fill="none" stroke="{red}" stroke-width="{bw:.2f}" stroke-linecap="round"/>')
            red_parts.append(f'<circle cx="{ex:.2f}" cy="{ey:.2f}" r="1.10" fill="{red}"/>')

    # 枢纽、主梢与主根圆点（均严格远离书脊带 x∈[140,156]）
    red_parts.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="2.00" fill="{cream}"/>')
    red_parts.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="1.05" fill="{red}"/>')
    red_parts.append(f'<circle cx="{x3:.2f}" cy="{y3:.2f}" r="1.65" fill="{red}"/>')
    node_parts.append(f'<circle cx="{x_root:.2f}" cy="{y_root:.2f}" r="2.40" fill="{ink}"/>')

    return ghost_parts + ink_parts + node_parts + red_parts


def _art_flow(rnd, sh: list[str]) -> list[str]:
    """flow（296×210 整幅跨页非镜像）：Tyler Hobbs 风格确定性流场。
    C2 光滑无折痕流场从封底左缘一路贯穿两页、自然跨过书脊（x=148）奔向封面右下方；
    唯一一条拾页红线居于流束上缘同行，过脊进入封面后平滑划出修长飞翼弧逸入中上部空白「余地」。"""
    ink, cream, red = sh[0], sh[1], sh[2]
    parts: list[str] = []

    f1, g1, p1 = rnd.uniform(0.013, 0.020), rnd.uniform(0.010, 0.017), rnd.uniform(0.0, math.tau)
    f2, g2, p2 = rnd.uniform(0.008, 0.015), rnd.uniform(0.014, 0.022), rnd.uniform(0.0, math.tau)
    f3, p3 = rnd.uniform(0.006, 0.011), rnd.uniform(0.0, math.tau)
    a1, a2, a3 = rnd.uniform(0.14, 0.21), rnd.uniform(0.08, 0.14), rnd.uniform(0.04, 0.08)
    drift = rnd.uniform(0.06, 0.12)

    def _sstep(t: float) -> float:
        t = max(0.0, min(1.0, t))
        return t * t * (3.0 - 2.0 * t)

    def field_angle(x: float, y: float) -> float:
        raw = (drift
               + a1 * math.sin(x * f1 + y * g1 + p1)
               + a2 * math.cos(x * f2 - y * g2 + p2)
               + a3 * math.sin((x + y * 0.5) * f3 + p3))
        # C2 平滑安全区绕流（无任何阶跃 max 折痕）
        w_back = _sstep((78.0 - x) / 52.0) * _sstep((88.0 - y) / 48.0)
        raw = raw * (1.0 - 0.75 * w_back) + 0.24 * w_back
        w_front = _sstep((x - 168.0) / 76.0) * _sstep((152.0 - y) / 62.0)
        raw = raw * (1.0 - 0.88 * w_front) + 0.30 * w_front
        return max(-0.28, min(0.44, raw))

    top_y0 = rnd.uniform(76.0, 88.0)

    def trace_spine_curve(sy: float, step: float = 2.2, max_steps: int = 165) -> list[tuple[float, float]]:
        pts = [(-2.0, sy)]
        x, y = -2.0, sy
        for _ in range(max_steps):
            th = field_angle(x, y)
            mx = x + math.cos(th) * (step * 0.5)
            my = y + math.sin(th) * (step * 0.5)
            th2 = field_angle(mx, my)
            nx = x + math.cos(th2) * step
            ny = y + math.sin(th2) * step
            if nx > 298.0 or ny > 209.0 or _in_safe_zone(nx, ny, pad=5.0):
                break
            pts.append((nx, ny))
            x, y = nx, ny
        return pts

    # 先沿上边界走一条自然流线作为整束流的天然顶部轮廓（绝不齐头截断，也避免后续线条穿切逃逸红线）
    crest_pts = trace_spine_curve(top_y0)

    def crest_y_at(x: float) -> float:
        if not crest_pts:
            return top_y0
        if x <= crest_pts[0][0]:
            return crest_pts[0][1]
        for (ax, ay), (bx, by) in zip(crest_pts, crest_pts[1:]):
            if ax <= x <= bx and bx > ax:
                t = (x - ax) / (bx - ax)
                return ay + (by - ay) * t
        return crest_pts[-1][1]

    cell = 2.7
    min_dist_sq = 2.45 * 2.45
    occupied: dict[tuple[int, int], list[tuple[float, float]]] = {}

    def too_close(x: float, y: float) -> bool:
        gx, gy = int(x // cell), int(y // cell)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for ox, oy in occupied.get((gx + dx, gy + dy), ()):
                    if (x - ox) ** 2 + (y - oy) ** 2 < min_dist_sq:
                        return True
        return False

    def occupy(pts: list[tuple[float, float]]) -> None:
        for x, y in pts:
            occupied.setdefault((int(x // cell), int(y // cell)), []).append((x, y))

    # 1. Visual Incident：唯一拾页红线居于上缘流束，自封底同行越过书脊，
    #    进入封面后用宽缓 S 形长弧优雅抬升、展平滑翔入中上部纯净空白「余地」
    y_red = top_y0 + rnd.uniform(7.0, 12.0)
    x_break = rnd.uniform(158.0, 172.0)   # 越过书脊后在封面左中缓步起势，绝无尖角钩
    red_pts = [(-2.0, y_red)]
    rx, ry = -2.0, y_red
    red_step = 2.1
    climb_angle = -rnd.uniform(0.56, 0.66)
    for _ in range(165):
        base_th = field_angle(rx, ry)
        if rx < x_break:
            th = base_th
        else:
            s = _sstep((rx - x_break) / 46.0)
            th = base_th * (1.0 - s) + climb_angle * s
            # 飞升进入中上部留白后舒缓展平如飞翼滑翔，停在刊名左侧黄金视点
            if ry < 98.0:
                glide_s = _sstep((98.0 - ry) / 42.0)
                th = th * (1.0 - 0.62 * glide_s)
        nx = rx + math.cos(th) * red_step
        ny = ry + math.sin(th) * red_step
        if nx > 236.0 or ny < 48.0 or _in_front_safe(nx, ny, pad=11.0):
            break
        red_pts.append((nx, ny))
        rx, ry = nx, ny
    occupy(red_pts)

    def trace_from_left(sy: float, step: float = 2.2, max_steps: int = 165) -> list[tuple[float, float]]:
        pts = [(-2.0, sy)]
        x, y = -2.0, sy
        for _ in range(max_steps):
            th = field_angle(x, y)
            mx = x + math.cos(th) * (step * 0.5)
            my = y + math.sin(th) * (step * 0.5)
            th2 = field_angle(mx, my)
            nx = x + math.cos(th2) * step
            ny = y + math.sin(th2) * step
            if nx > 298.0 or ny > 209.0 or _in_safe_zone(nx, ny, pad=5.0):
                break
            if too_close(nx, ny):
                break
            pts.append((nx, ny))
            x, y = nx, ny
        return pts

    def trace_fill(sx: float, sy: float, step: float = 2.2, max_steps: int = 85) -> list[tuple[float, float]]:
        def march(direction: float) -> list[tuple[float, float]]:
            x, y = sx, sy
            out = []
            for _ in range(max_steps):
                th = field_angle(x, y)
                mx = x + direction * math.cos(th) * (step * 0.5)
                my = y + direction * math.sin(th) * (step * 0.5)
                th2 = field_angle(mx, my)
                nx = x + direction * math.cos(th2) * step
                ny = y + direction * math.sin(th2) * step
                if nx < -2.0 or nx > 298.0 or ny > 209.0 or ny < crest_y_at(nx) + 1.5 or _in_safe_zone(nx, ny, pad=5.0):
                    break
                if too_close(nx, ny):
                    break
                out.append((nx, ny))
                x, y = nx, ny
            return out

        fwd = march(1.0)
        bwd = march(-1.0)
        bwd.reverse()
        return bwd + [(sx, sy)] + fwd

    cream_lines: list[str] = []
    ink_lines: list[str] = []
    dot_marks: list[str] = []
    line_idx = 0

    # 2. 沿封底左缘播种，贯通封底与封面两页（跳过与红线过近的起始位置，保证红线起飞处干干净净无黑线横切）
    y_cur = top_y0
    while y_cur <= 207.0:
        sy = y_cur + rnd.uniform(-0.30, 0.30)
        if not too_close(0.0, sy):
            pts = trace_from_left(sy)
            if len(pts) >= 12:
                occupy(pts)
                is_cream = (line_idx % 4 == 1)
                if is_cream:
                    w = rnd.uniform(1.05, 1.50)
                    cream_lines.append(f'<path d="{_smooth_path(pts)}" fill="none" stroke="{cream}" stroke-width="{w:.2f}" stroke-linecap="round"/>')
                else:
                    w = rnd.uniform(1.38, 1.72) if (line_idx % 7 == 0) else rnd.uniform(0.58, 0.96)
                    ink_lines.append(f'<path d="{_smooth_path(pts)}" fill="none" stroke="{ink}" stroke-width="{w:.2f}" stroke-linecap="round"/>')
                line_idx += 1
        y_cur += 3.55

    # 3. 沿跨页若干断面补种流畅填束，让两页下半部节奏均衡
    for sx in (52.0, 104.0, 160.0, 206.0, 250.0):
        yc = crest_y_at(sx) + 4.5
        while yc <= 206.0:
            if not too_close(sx, yc):
                pts = trace_fill(sx + rnd.uniform(-1.5, 1.5), yc + rnd.uniform(-0.8, 0.8))
                if len(pts) >= 12:
                    occupy(pts)
                    is_cream = (line_idx % 4 == 1)
                    if is_cream:
                        w = rnd.uniform(1.05, 1.45)
                        cream_lines.append(f'<path d="{_smooth_path(pts)}" fill="none" stroke="{cream}" stroke-width="{w:.2f}" stroke-linecap="round"/>')
                    else:
                        w = rnd.uniform(0.60, 0.96)
                        ink_lines.append(f'<path d="{_smooth_path(pts)}" fill="none" stroke="{ink}" stroke-width="{w:.2f}" stroke-linecap="round"/>')
                    line_idx += 1
            yc += 5.4

    # 极克制的三色实心落点（贴近右下远端边缘，视觉轻盈不突兀）
    dot_marks.append(f'<circle cx="286.00" cy="204.50" r="0.80" fill="{ink}"/>')
    dot_marks.append(f'<circle cx="281.50" cy="204.50" r="0.80" fill="{cream}"/>')

    parts.extend(cream_lines)
    parts.extend(ink_lines)
    parts.extend(dot_marks)
    if len(red_pts) >= 4:
        parts.append(f'<path d="{_smooth_path(red_pts)}" fill="none" stroke="{red}" stroke-width="1.95" stroke-linecap="round"/>')
        ex, ey = red_pts[-1]
        parts.append(f'<circle cx="{ex:.2f}" cy="{ey:.2f}" r="2.00" fill="{red}"/>')
    return parts

def _art_gridgap(rnd, sh: list[str]) -> list[str]:
    """gridgap（296×210 整幅跨页非镜像）：Vera Molnár 风格微扰动网格铺满两页，
    封底呈平静有序的网格矩阵，大块空洞（「余地」）落在封面页并与右上刊名区自然贯通，
    空洞内缘仅一枚拾页红方格轻巧脱队。"""
    ink, cream, red = sh[0], sh[1], sh[2]
    parts: list[str] = []

    step = 11.4
    size = 8.4
    cols, rows = 24, 16
    x0 = 12.7                  # 第 11 列右缘 146.5、第 12 列左缘 149.5 → 书脊 x=148.0 恰好在标准网格缝正中
    y0 = 15.5                  # 顶底各约 15.5mm 匀称边距

    # 大块空洞（「余地」）落在封面页核心（c∈[15.6, 17.4], r∈[5.2, 7.0]）
    vc = rnd.uniform(15.6, 17.4)
    vr = rnd.uniform(5.2, 7.0)
    rx_void = rnd.uniform(2.7, 3.2)
    ry_void = rnd.uniform(2.9, 3.5)

    active: set[tuple[int, int]] = set()
    void_cells: list[tuple[int, int]] = []
    for c in range(cols):
        for r in range(rows):
            # 1. 封底左上落款安全区（x∈[8,44], y∈[10,48]）与封面右上刊名安全区（x∈[252,288], y∈[10,100]）
            if c <= 3 and r <= 3:
                continue
            if c >= 20 and r <= 7:
                continue
            # 2. 顶部与外页边适度呼吸，避免厚重贴边
            if r == 0 and (c in (4, 19) or rnd.random() < 0.42):
                continue
            if c == 0 and r <= 5 and rnd.random() < 0.45:
                continue
            if c == 23 and (r < 10 or rnd.random() < 0.40):
                continue
            if r == 15 and (c <= 1 or c >= 21) and rnd.random() < 0.35:
                continue
            # 3. 封面页「余地」大空洞（主体落在封面页 c >= 12，封底保留完整秩序形成非镜像张力）
            d_ell = ((c - vc) / rx_void) ** 2 + ((r - vr) / ry_void) ** 2
            jitter = rnd.uniform(-0.16, 0.20)
            if c >= 12 and d_ell + jitter < 1.0:
                void_cells.append((c, r))
                continue
            # 4. 打通通往封面右上安全区的开放豁口，连成阔大负空间
            if c in (18, 19) and abs(r - vr) <= 1.8 and rnd.random() < 0.85:
                continue
            active.add((c, r))

    void_ref = void_cells or [(int(round(vc)), int(round(vr)))]
    cream_parts: list[str] = []
    ink_parts: list[str] = []
    ink_dot_budget = 4

    for c, r in sorted(active):
        min_d = min(math.hypot(c - uc, r - ur) for uc, ur in void_ref)
        disorder = max(0.0, 1.0 - min_d / 6.0)
        ang = rnd.uniform(-1.0, 1.0) * (0.9 + 9.2 * disorder)
        dx = rnd.uniform(-1.0, 1.0) * (0.16 + 1.20 * disorder)
        dy = rnd.uniform(-1.0, 1.0) * (0.16 + 1.20 * disorder)
        # 紧邻书脊的两列限制横向偏移，保持书脊中缝利落干净
        if c in (11, 12):
            dx = max(-0.55, min(0.55, dx))
        x = x0 + c * step + dx
        y = y0 + r * step + dy
        if _in_front_safe(x + size, y, pad=2.0) or _in_back_safe(x, y, pad=2.0):
            continue
        cx, cy = x + size * 0.5, y + size * 0.5
        tf = f' transform="rotate({ang:.1f} {cx:.2f} {cy:.2f})"'

        roll = rnd.random()
        if roll < 0.20:
            cream_parts.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{size:.2f}" height="{size:.2f}" fill="{cream}"{tf}/>')
            if (ink_dot_budget > 0 and disorder < 0.40 and c not in (11, 12)
                    and not _in_spine_band(cx, pad=2.0) and rnd.random() < 0.14):
                dot = 1.9
                ink_parts.append(
                    f'<rect x="{cx - dot * 0.5:.2f}" y="{cy - dot * 0.5:.2f}" width="{dot:.2f}" height="{dot:.2f}" fill="{ink}"{tf}/>'
                )
                ink_dot_budget -= 1
        elif roll < 0.38 and disorder > 0.32:
            # 面向封面「余地」敞开的 Vera Molnár 三边线框
            s = size
            if c < vc:
                d = f"M{x + s:.2f} {y:.2f}H{x:.2f}V{y + s:.2f}H{x + s:.2f}"
            elif c > vc:
                d = f"M{x:.2f} {y:.2f}H{x + s:.2f}V{y + s:.2f}H{x:.2f}"
            elif r > vr:
                d = f"M{x:.2f} {y:.2f}V{y + s:.2f}H{x + s:.2f}V{y:.2f}"
            else:
                d = f"M{x:.2f} {y + s:.2f}V{y:.2f}H{x + s:.2f}V{y + s:.2f}"
            ink_parts.append(
                f'<path d="{d}" fill="none" stroke="{ink}" stroke-width="0.58" stroke-linecap="square"{tf}/>'
            )
        elif roll < 0.43:
            ink_parts.append(
                f'<rect x="{x:.2f}" y="{y:.2f}" width="{size:.2f}" height="{size:.2f}" fill="none" stroke="{ink}" stroke-width="0.56"{tf}/>'
            )
            ins = 2.1
            ink_parts.append(
                f'<rect x="{x + ins:.2f}" y="{y + ins:.2f}" width="{size - 2 * ins:.2f}" height="{size - 2 * ins:.2f}" '
                f'fill="none" stroke="{ink}" stroke-width="0.44"{tf}/>'
            )
        else:
            ink_parts.append(
                f'<rect x="{x:.2f}" y="{y:.2f}" width="{size:.2f}" height="{size:.2f}" fill="none" stroke="{ink}" stroke-width="0.56"{tf}/>'
            )

    parts.extend(cream_parts)
    parts.extend(ink_parts)

    # Visual Incident：封面大空洞内唯一一枚轻巧脱队的拾页红主角（严格避开书脊带与右上安全区）
    candidates = [p for p in void_cells if 14 <= p[0] <= 18 and 4 <= p[1] <= 9]
    if candidates:
        candidates.sort(key=lambda p: abs(p[0] - (vc - 0.25)) + abs(p[1] - (vr + 0.30)))
        rc, rr = candidates[0]
    else:
        rc = max(14, min(18, int(round(vc))))
        rr = max(4, min(9, int(round(vr))))
    rx = x0 + rc * step + rnd.uniform(-1.0, 1.4)
    ry = y0 + rr * step + rnd.uniform(-1.0, 1.4)
    rang = rnd.uniform(10.0, 16.0) * (1 if rnd.random() < 0.5 else -1)
    rcx, rcy = rx + size * 0.5, ry + size * 0.5
    parts.append(
        f'<rect x="{rx - 1.5:.2f}" y="{ry + 1.4:.2f}" width="{size:.2f}" height="{size:.2f}" '
        f'fill="none" stroke="{cream}" stroke-width="0.90" transform="rotate({rang * 0.42:.1f} {rcx:.2f} {rcy:.2f})"/>'
    )
    parts.append(
        f'<rect x="{rx:.2f}" y="{ry:.2f}" width="{size:.2f}" height="{size:.2f}" '
        f'fill="{red}" transform="rotate({rang:.1f} {rcx:.2f} {rcy:.2f})"/>'
    )
    mx, my = rx + size + 5.0, ry - 4.2
    if not _in_front_safe(mx + 2.8, my, pad=3.0) and not _in_spine_band(mx, pad=2.0):
        parts.append(
            f'<rect x="{mx:.2f}" y="{my:.2f}" width="2.80" height="2.80" fill="{cream}" '
            f'transform="rotate({-rang * 0.55:.1f} {mx + 1.4:.2f} {my + 1.4:.2f})"/>'
        )
    if ink_dot_budget == 4:
        parts.append(f'<rect x="{x0 + 13 * step + 3.2:.2f}" y="{y0 + 15 * step + 3.2:.2f}" width="2.00" height="2.00" fill="{ink}"/>')
    return parts


def _mirror_spread(half_body: str) -> str:
    """将 148×210 单页封面片段排成 296×210 镜像跨页（左半封底镜像、右半封面原样），各自裁切不跨脊串色。"""
    back = (
        '<svg x="0" y="0" width="148" height="210" viewBox="0 0 148 210" overflow="hidden">'
        f'<g transform="translate(148 0) scale(-1 1)">{half_body}</g>'
        '</svg>'
    )
    front = (
        '<svg x="148" y="0" width="148" height="210" viewBox="0 0 148 210" overflow="hidden">'
        f'{half_body}'
        '</svg>'
    )
    return back + front


def cover_spread(
    seed: int,
    pal: dict,
    motif: str = "fan",
    svg: str | None = None,
    spread_svg: str | None = None,
) -> str:
    """返回 296×210 坐标系下的封面+封底整幅跨页 SVG 内部元素（左半 x∈[0,148] 封底，右半 x∈[148,296] 封面）。

    motif：
    - fan：十张纸从左下角扇形展开（老图案，右半画封面、左半镜像封底）；
    - stack：八张纸叠在左下（老图案，左半镜像）；
    - scatter：十张纸散落下半页（老图案，左半镜像）；
    - flow：296×210 整幅流场，流线从左到右贯穿两页，唯一拾页红线在封面逸出到空白；
    - gridgap：296×210 整幅扰动网格，大块空洞「余地」落在封面页；
    - branch：296×210 整幅分岔树，从封底左下生长越过书脊，拾页红枝伸进封面空白；
    - svg：自写片段；给了 spread_svg 时按 296×210 直接整幅输出，只给 svg 时按 148×210 镜像。
    """
    rnd = random.Random(int(seed))
    sh = pal["shapes"]
    if motif == "svg":
        if spread_svg:
            return spread_svg
        if svg:
            return _mirror_spread(svg)
    elif motif == "flow":
        return "".join(_art_flow(rnd, sh))
    elif motif == "gridgap":
        return "".join(_art_gridgap(rnd, sh))
    elif motif == "branch":
        return "".join(_art_branch(rnd, sh))

    parts: list[str] = []
    if motif == "stack":
        for i in range(8):
            x, y, a = 14 + i * 2.2 + rnd.uniform(-1, 1), 150 - i * 3.6 + rnd.uniform(-1, 1), rnd.uniform(-5, 5)
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="56" height="78" fill="{sh[i % 3]}" '
                         f'transform="rotate({a:.1f} {x + 28:.1f} {y + 39:.1f})"/>')
    elif motif == "scatter":
        for i in range(10):
            x, y, a = rnd.uniform(4, 96), rnd.uniform(96, 168), rnd.uniform(-40, 40)
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="30" height="42" fill="{sh[i % 3]}" '
                         f'transform="rotate({a:.1f} {x + 15:.1f} {y + 21:.1f})"/>')
    else:
        cx, cy, n, w, h = 26, 232, 10, 44, 150   # 扇子的轴心在页面左下角外面一点
        for i in range(n):
            a = -24 + i * (96 / (n - 1)) + rnd.uniform(-1.2, 1.2)
            parts.append(f'<rect x="{cx}" y="{cy - h}" width="{w}" height="{h}" fill="{sh[i % 3]}" '
                         f'fill-opacity="0.9" transform="rotate({a:.1f} {cx} {cy})"/>')
    return _mirror_spread("".join(parts))


def cover_pages(
    seed: int,
    pal: dict,
    motif: str = "fan",
    svg: str | None = None,
    spread_svg: str | None = None,
) -> tuple[str, str]:
    """用同一份 296×210 跨页 body，输出 (front_svg, back_svg) 两张完整 A5 SVG。
    封面取右半 viewBox="148 0 148 210"，封底取左半 viewBox="0 0 148 210"。"""
    body = cover_spread(seed, pal, motif=motif, svg=svg, spread_svg=spread_svg)
    front = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="148 0 148 210" width="148mm" height="210mm">{body}</svg>'
    back = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 148 210" width="148mm" height="210mm">{body}</svg>'
    return front, back


def cover_art(
    seed: int,
    pal: dict,
    mirror: bool = False,
    motif: str = "fan",
    svg: str | None = None,
    spread_svg: str | None = None,
) -> str:
    """向后兼容包装：mirror=False 返回封面（front），mirror=True 返回封底（back）。"""
    front, back = cover_pages(seed, pal, motif=motif, svg=svg, spread_svg=spread_svg)
    return back if mirror else front


def cover_image_pages(
    src: Path,
    cache_dir: Path,
    focus: float = 0.5,
    focus_y: float = 0.5,
) -> dict:
    """将无字横幅跨页图按 296:210 裁切并平分为左右两半（左=封底 back、右=封面 front）存入 cache_dir。

    - focus / focus_y ∈ [0, 1] 控制宽高比不一致时的裁切重心（默认居中 0.5）；
    - ppi 为单半页（148mm×210mm，即 5.8268in×8.2677in）在宽、高方向有效分辨率的较小值；
    - field 取裁切后跨页图四周 3% 边带像素的中位 RGB 颜色（#RRGGBB），用作 @page 背景色；
    - 带源文件 mtime/size 与 focus 参数的缓存键，参数或图片变动时自动重新切图。
    """
    from PIL import Image, ImageOps

    src = Path(src)
    cache_dir = Path(cache_dir)
    if not src.exists():
        raise FileNotFoundError(f"找不到封面跨页图：{src}")
    focus = max(0.0, min(1.0, float(focus)))
    focus_y = max(0.0, min(1.0, float(focus_y)))

    st = src.stat()
    sig = f"{src.resolve()}|{st.st_mtime_ns}|{st.st_size}|{focus:.4f}|{focus_y:.4f}"
    key = hashlib.sha1(sig.encode("utf-8")).hexdigest()[:12]
    cache_dir.mkdir(parents=True, exist_ok=True)
    front_path = cache_dir / f"{src.stem}.{key}.front.png"
    back_path = cache_dir / f"{src.stem}.{key}.back.png"
    meta_path = cache_dir / f"{src.stem}.{key}.meta.json"

    if front_path.exists() and back_path.exists() and meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            return {"front": front_path, "back": back_path, "ppi": float(meta["ppi"]), "field": str(meta["field"])}
        except Exception:
            pass

    im = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    w, h = im.size
    if w < 4 or h < 4:
        raise ValueError(f"封面图片尺寸过小：{w}×{h}")

    target_ratio = 296.0 / 210.0
    if w / h > target_ratio:
        crop_h = h
        crop_w = min(w, int(round(h * target_ratio)))
        if crop_w % 2 == 1:
            crop_w = crop_w - 1 if crop_w > 2 else 2
        x0 = int(round((w - crop_w) * focus))
        y0 = 0
    else:
        crop_w = w if w % 2 == 0 else max(2, w - 1)
        crop_h = min(h, int(round(crop_w / target_ratio)))
        x0 = int(round((w - crop_w) * focus))
        y0 = int(round((h - crop_h) * focus_y))

    spread_im = im.crop((x0, y0, x0 + crop_w, y0 + crop_h))
    half_w = crop_w // 2
    back_im = spread_im.crop((0, 0, half_w, crop_h))
    front_im = spread_im.crop((half_w, 0, crop_w, crop_h))

    # 有效 ppi：单半页 148mm×210mm（5.8268in×8.2677in），取宽/高 ppi 较小值
    ppi_x = half_w / (148.0 / 25.4)
    ppi_y = crop_h / (210.0 / 25.4)
    ppi = round(min(ppi_x, ppi_y), 1)

    # 采样四周 3% 边带像素的中位 RGB 作为 @page 背景色
    bw = max(1, crop_w * 3 // 100)
    bh = max(1, crop_h * 3 // 100)
    strips = [
        spread_im.crop((0, 0, crop_w, bh)),
        spread_im.crop((0, crop_h - bh, crop_w, crop_h)),
    ]
    if crop_h > 2 * bh:
        strips.extend([
            spread_im.crop((0, bh, bw, crop_h - bh)),
            spread_im.crop((crop_w - bw, bh, crop_w, crop_h - bh)),
        ])
    else:
        strips.extend([
            spread_im.crop((0, 0, bw, crop_h)),
            spread_im.crop((crop_w - bw, 0, crop_w, crop_h)),
        ])
    pixels: list[tuple[int, int, int]] = []
    for strip in strips:
        raw = list(strip.get_flattened_data()) if hasattr(strip, "get_flattened_data") else list(strip.getdata())
        pixels.extend(raw)
    stride = max(1, len(pixels) // 60000)
    sampled = pixels[::stride]
    mid = len(sampled) // 2
    r_med = sorted(q[0] for q in sampled)[mid]
    g_med = sorted(q[1] for q in sampled)[mid]
    b_med = sorted(q[2] for q in sampled)[mid]
    field = f"#{r_med:02X}{g_med:02X}{b_med:02X}"

    back_im.save(back_path, format="PNG")
    front_im.save(front_path, format="PNG")
    meta_path.write_text(
        json.dumps({"ppi": ppi, "field": field, "half_size": [half_w, crop_h]}, ensure_ascii=False),
        encoding="utf-8",
    )
    return {"front": front_path, "back": back_path, "ppi": ppi, "field": field}

def cn_date(date: str) -> tuple[str, str]:
    """"2026-10-13" → ("二〇二六年", "十月")"""
    digits = "〇一二三四五六七八九"
    y, m = date.split("-")[:2]
    m = int(m)
    month = ("十" if m >= 10 else "") + (digits[m % 10] if m % 10 else "")
    return "".join(digits[int(c)] for c in y) + "年", month + "月"


SHADOW_PAD_MM = 4.8   # 阴影图四周留的边（显示时用负 margin 抵掉，封面本身的大小不变）


def shadowed(src: Path, paper: str = "#FFFFFF") -> Path:
    """给书影加一圈柔和的阴影，直接画进图片里（PDF 里就是一张普通位图，打印一定出得来）。
    输出高 820px = 封面 700px + 上下各 60px 边；按 12.5px/mm 显示（高 65.6mm，封面本身 56mm）。"""
    from PIL import Image, ImageDraw, ImageFilter

    out = src.with_name(src.name.rsplit(".", 1)[0] + ".shadow.png")
    if out.exists() and out.stat().st_mtime >= src.stat().st_mtime:
        return out
    im = Image.open(src).convert("RGB")
    im = im.resize((max(1, round(im.width * 700 / im.height)), 700), Image.LANCZOS)
    pad = 60
    W, H = im.width + 2 * pad, im.height + 2 * pad
    canvas = Image.new("RGB", (W, H), paper)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rectangle([pad + 8, pad + 14, pad + 8 + im.width, pad + 14 + im.height], fill=80)
    mask = mask.filter(ImageFilter.GaussianBlur(13))
    canvas.paste(Image.new("RGB", (W, H), "#000000"), mask=mask)
    canvas.paste(im, (pad, pad))
    ImageDraw.Draw(canvas).rectangle([pad, pad, pad + im.width - 1, pad + im.height - 1], outline="#CFC9BE", width=1)
    canvas.save(out)
    return out


def prepared_image(src: Path) -> tuple[Path, int, int]:
    """插图进版前的两件事（rules/typesetting：内页白底、位图 ≥ 150ppi）：
    1. 灰底扫描图（四边中位亮度 < 245、近乎无彩）按边缘亮度拉到纸白，存成 *.white.png；彩图和白底图不动。
    2. 返回原图像素，排版时按 150ppi 限制置入宽度。"""
    from PIL import Image
    im = Image.open(src)
    w, h = im.size
    rgb = im.convert("RGB")
    bw, bh = max(1, w * 3 // 100), max(1, h * 3 // 100)
    px = [q for part in (rgb.crop((0, 0, w, bh)), rgb.crop((0, h - bh, w, h)), rgb.crop((0, 0, bw, h)), rgb.crop((w - bw, 0, w, h)))
          for q in part.getdata()]
    lum = sorted(0.299 * r + 0.587 * g + 0.114 * b for r, g, b in px)
    med = lum[len(lum) // 2]
    chroma = max(abs(r - g) + abs(g - b) for r, g, b in px[:: max(1, len(px) // 3000)])
    if med >= 245 or chroma > 40:                       # 白底不动；彩图不动
        return src, w, h
    # 灰底是哪一级灰：取四边亮度的 25 分位（灰色面板至少占四边的 1/4）；它低于 150 说明是黑框或反白图，不碰
    white = lum[len(lum) // 4]
    if white < 150:
        white = med
    if white < 150:
        return src, w, h
    out = src.with_name(src.name.rsplit(".", 1)[0] + ".white.png")
    if not (out.exists() and out.stat().st_mtime >= src.stat().st_mtime):
        lut = [min(255, round(v * 255 / white)) for v in range(256)]   # 灰底拉到纸白，线条按比例提亮
        rgb.convert("L").point(lut).save(out)
    return out, w, h


def _img_view(path: Path, caption: str, box: bool = False) -> dict:
    src, w, h = prepared_image(path)
    max_w = min(116, w / 152 * 25.4)                   # 置入宽 ≤ 原图像素 ÷ 152 × 25.4mm → 有效分辨率 > 150ppi（留一点余量）
    return {"type": "img", "src": src.resolve().as_uri(), "style": f"max-width: {max_w:.1f}mm",   # 加在 figure 上，方框里不超出
            "caption": _spacing(inline(caption)) if caption else ""}


def _tidy_heading(text: str) -> str:
    """小标题里的 "1.1 | 可能性空间" 去掉竖线；"问题一赢家…" 这种序号和标题之间补一个全角空格。"""
    t = re.sub(r"\s*\|\s*", "\u3000", text.strip())
    t = re.sub(r"^((?:问题|步骤|原则|方法|策略|秘诀|第)\s*[一二三四五六七八九十\d]+[章节条步]?)(?=[^\s\u3000，。：:、])", "\\1\u3000", t)
    return re.sub(r"^(\d+(?:\.\d+)*)(?=[\u3400-\u9fff])", "\\1\u3000", t)


def _tidy_num(text: str) -> str:
    """条目开头的 "1." / "1、" 统一成全角 "1．"，❶ 这类保留。"""
    return re.sub(r"^\s*(\d{1,2})[．.、]\s*", r"\1．", text)


def _walk(html_blocks: list[dict]):
    """所有带 html 的叶子（list / box 里的也算）。"""
    for hb in html_blocks:
        if hb["type"] in ("list", "box"):
            yield from _walk(hb["items"])
        elif "html" in hb:
            yield hb


def _footnotes(html_blocks: list[dict], notes: list[dict]) -> None:
    """脚注：在正文第一次出现 term 的地方，紧跟着插一个 float: footnote 的 span。"""
    for n in notes or []:
        term, note = inline(n["term"]), _spacing(_no_stretch(inline(n["note"])))   # 注文里的西文词间空格也不拉伸
        for hb in _walk(html_blocks):
            if term not in hb["html"]:
                continue
            hb["html"] = hb["html"].replace(term, f'{term}<span class="fn">{note}</span>', 1)
            break


_CN_NUM = {c: i for i, c in enumerate("〇一二三四五六七八九")}


def _cn2int(s: str) -> int:
    if s.isdigit():
        return int(s)
    if "十" in s:
        a, b = s.split("十", 1)
        return (_CN_NUM[a] if a else 1) * 10 + (_CN_NUM[b] if b else 0)
    return _CN_NUM[s]


def _chapter_label(title: str) -> str:
    """扉页「本期选读」的章节标签统一成「第 N 章　章名」（rules/typesetting；check ⑬）：
    "05 xxx" / "第五章xxx" / "第4章 xxx" / "Chapter 4: xxx" 都归到一个体例；认不出章号的原样保留。"""
    t = re.sub(r"[\u3000\u2003\s]+", " ", title).strip()
    m = (re.match(r"^第\s*([〇一二三四五六七八九十]+|\d{1,3})\s*[章讲回篇]\s*[、．.:：|｜]?\s*(.*)$", t)
         or re.match(r"^(?:chapter|ch\.?)\s*(\d{1,3})\s*[.:：]?\s*(.*)$", t, re.I)
         or re.match(r"^0*(\d{1,3})\s*[、．.:：|｜]\s*(.*)$|^0*(\d{1,3})\s+(.*)$", t))
    if not m:
        return t
    g = [x for x in m.groups() if x is not None]
    try:
        n = _cn2int(g[0])
    except KeyError:
        return t
    rest = g[1].strip() if len(g) > 1 else ""
    return f"第 {n} 章" + (f"\u3000{rest}" if rest else "")


def _piece_view(piece: dict, book: dict, zh: dict | None, issue_dir: Path) -> dict:
    ch, blocks, _, _ = translate.selected(piece, book)
    title = ch["title"]
    if zh:
        # 译文按段对应，type 以原文为准（原文解析可能后来把某段识别成了小标题）；译文也过一遍字符体例
        blocks = [{**o, "text": normalize_zh(z["text"])} for o, z in zip(blocks, zh["blocks"])]
        title = normalize_zh(zh.get("title") or title)
    piece = {**piece, "context": normalize_zh(piece.get("context") or ""), "intro": normalize_zh(piece.get("intro") or ""),
             "notes": [{**n, "note": normalize_zh(n["note"])} for n in piece.get("notes") or []]}
    chars = sum(len(CJK.findall(b["text"])) for b in blocks)
    top = min((b.get("level", 5) for b in blocks if b["type"] == "h"), default=5)   # 本篇最高一级小标题

    def view(b: dict) -> dict:
        if b["type"] == "verse":
            return {"type": "verse", "html": "<br>".join(inline(l) for l in b["text"].split("\n"))}
        if b["type"] == "img":
            return _img_view(issue_dir / "books" / b["src"], b.get("caption") or "")
        if b["type"] == "list":
            return {"type": "list", "items": [{"type": "li", "num": bool(_NUM_ITEM.match(it["text"])),
                                               "html": _spacing(_no_stretch(inline(_tidy_num(it["text"]))))} for it in b["items"]]}
        if b["type"] == "box":
            items = []
            for it in b["items"]:
                if it["type"] == "img":
                    items.append(_img_view(issue_dir / "books" / it["src"], it.get("caption") or "", box=True))
                elif _NUM_ITEM.match(it["text"]):
                    items.append({"type": "li", "num": True, "html": _spacing(_no_stretch(inline(_tidy_num(it["text"]))))})
                elif len(it["text"]) <= 16 and not re.search(r"[。！？；，]", it["text"]):
                    items.append({"type": "h", "html": _spacing(inline(it["text"]))})
                else:
                    items.append({"type": "p", "html": _spacing(_no_stretch(inline(it["text"])))})
            return {"type": "box", "title": _spacing(inline(b["title"])) if b.get("title") else "", "items": items}
        if b["type"] == "h":
            return {"type": "h", "sub": b.get("level", 5) > top, "html": _spacing(inline(_tidy_heading(b["text"])))}
        return {"type": b["type"], "html": _spacing(_no_stretch(inline(b["text"])))}

    html_blocks = [view(b) for b in _shape(blocks, ch["title"])]
    _footnotes(html_blocks, piece.get("notes"))
    excerpted = bool(piece.get("excerpt"))
    chapter_label = _chapter_label(title if zh else ch["title"])
    if excerpted:
        sub = piece.get("title")
        chapter_label += f"（节选：{sub}）" if sub and sub not in ch["title"] else "（节选）"
    book_title = book.get("display_title") or book.get("title")
    # 扉页上的大书名：长书名在"与/和"之后换行，再长就缩小字号，免得在不该断的地方断
    title_html, title_pt = inline(book_title), 22
    if len(book_title) > 7 and (m := re.search(r"[与和及：]", book_title)) and 2 <= m.end() <= len(book_title) - 2:
        title_html = inline(book_title[: m.end()]) + "<br>" + inline(book_title[m.end():])
    else:
        title_pt = max(14, min(22, int(59 / (len(book_title) + 2) / 0.3528)))   # 书名栏宽 60mm，连书名号排成一行
    return {
        **piece,
        "book_title": book_title,
        "title_html": title_html,
        "title_pt": title_pt,
        "original_title": book.get("original_title"),
        "author": book.get("author", ""),
        "translator": book.get("translator"),
        "year": book.get("year"),
        "source": book.get("source", ""),
        "chapter_title": piece.get("title") or title,
        "original_chapter": ch["title"],
        "chapter_label": chapter_label,
        "context_html": _spacing(inline(piece.get("context") or "")),
        "intro_html": _spacing(inline(piece.get("intro") or "")),
        "cover_url": shadowed((issue_dir / "books" / book["cover"]).resolve()).as_uri() if book.get("cover") else None,
        "excerpted": excerpted,
        "translated": bool(zh),
        "chars": chars,
        "blocks": html_blocks,
    }


def render(selection: dict, books: dict[str, dict], out_pdf: Path, config: dict, issue_dir: Path | None = None) -> int:
    from jinja2 import Environment, FileSystemLoader, select_autoescape
    from weasyprint import HTML

    issue_dir = issue_dir or out_pdf.parent   # 译文、封面、插图都在期目录里；--out 另存时要单独给
    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(["html"]))
    tpl = env.get_template("issue.html")
    pieces = [_piece_view(p, books[p["book"]], translate.load(issue_dir, p, books[p["book"]]), issue_dir)
              for p in selection["pieces"]]
    cover = dict(config.get("cover") or {})
    date = str(selection["issue"]["date"])
    seed = int(cover.get("seed") or selection["issue"].get("number") or (int(re.sub(r"\D", "", date) or 1) % 9973))
    mode = cover.get("mode") or "program"
    if mode == "image":
        img_rel = cover.get("image")
        if not img_rel:
            raise ValueError("cover.json 的 mode 为 image 时必须提供 image 路径")
        img_src = Path(img_rel)
        if not img_src.is_absolute():
            img_src = issue_dir / img_src
        focus = float(cover.get("focus", 0.5))
        focus_y = float(cover.get("focus_y", 0.5))
        sliced = cover_image_pages(img_src, issue_dir / ".cover-cache", focus=focus, focus_y=focus_y)
        pal = {
            "name": "image",
            "field": sliced["field"],
            "shapes": [INK, CREAM, RED],
            "ink": cover.get("ink") or INK,
        }
        cover_svg = f'<img class="art" src="{sliced["front"].resolve().as_uri()}" alt="">'
        back_svg = f'<img class="art" src="{sliced["back"].resolve().as_uri()}" alt="">'
    else:
        pal = dict(palette(seed, config))
        if cover.get("ink"):
            pal["ink"] = cover["ink"]
        motif = cover.get("motif") or "fan"
        cover_svg, back_svg = cover_pages(
            seed, pal, motif=motif, svg=cover.get("svg"), spread_svg=cover.get("spread_svg")
        )
    ctx = {"issue": selection["issue"], "pieces": pieces, "cfg": config, "fonts": (ROOT / "fonts").as_uri(),
           "F": FONT_COMBOS.get(config.get("fonts") or "B", FONT_COMBOS["B"]),
           "pal": pal, "cover": cover, "mast_font": MAST_FONTS.get(cover.get("mast") or "kai", "KaiTi"),
           "cover_svg": cover_svg,
           "back_svg": back_svg,
           "cn_date": cn_date(date)}

    # 默认不补页。config 里 pad_to_4: true 时，补空白笔记页凑成 4 的倍数（骑马钉印刷需要）
    pad = 0
    for _ in range(2 if config.get("pad_to_4") else 1):
        html = tpl.render(**ctx, note_pages=pad)
        doc = HTML(string=html, base_url=str(ROOT)).render()
        n = len(doc.pages)
        if not config.get("pad_to_4") or n % 4 == 0:
            break
        pad += 4 - n % 4
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    (out_pdf.with_suffix(".html")).write_text(html, encoding="utf-8")
    doc.write_pdf(str(out_pdf))
    return len(doc.pages)
