"""第 9 步：拼装成杂志 PDF（A5）。封面封底按 cover.json 画，版式见 rules/typesetting/。

版式是中文优先的：正文宋体、首行缩进两字、小标题黑体。英文选篇必须先经过 translate 这一步。
"""
from __future__ import annotations

import math
import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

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


def _in_safe_zone(x: float, y: float, pad: float = 0.0) -> bool:
    """右上角刊名与日期安全区（148×210mm）：刊名占 x∈[111,132] y∈[17,62]，日期 y∈[78,90]。
    镜像后同时保护封底左上角 colophon。"""
    return x >= 92.0 - pad and y <= 106.0 + pad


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
    """branch：控制论树状分岔（L-system/递归分支）。
    底层米白为潜在可能性空间，主体深墨自书脊舒展生发并避开右上文字安全区，
    唯有一条拾页红主枝在枢纽节点顺势破冠而出，以舒展单向长弧伸入空白「余地」并生出细微自主分岔。"""
    ink, cream, red = sh[0], sh[1], sh[2]
    ghost_parts: list[str] = []
    ink_parts: list[str] = []
    node_parts: list[str] = []
    red_parts: list[str] = []

    y_root = 188.0 + rnd.uniform(-5.0, 4.0)
    base_angle = -40.0 + rnd.uniform(-4.0, 3.0)

    def grow(x: float, y: float, angle_deg: float, length: float, depth: int, width: float,
             color: str, target: list[str], is_ghost: bool,
             pivots: list[tuple[float, float, float, list[tuple[float, float]]]],
             trail: list[tuple[float, float]]) -> None:
        if depth <= 0 or length < 6.0:
            return
        rad = math.radians(angle_deg)
        nx = x + math.cos(rad) * length
        ny = y + math.sin(rad) * length

        # 柔和避让右上文字安全区
        if _in_safe_zone(nx, ny, pad=5.0):
            angle_deg += 24.0 if angle_deg > -58.0 else -22.0
            rad = math.radians(angle_deg)
            nx = x + math.cos(rad) * (length * 0.76)
            ny = y + math.sin(rad) * (length * 0.76)
            if _in_safe_zone(nx, ny, pad=3.0):
                return
        if nx < 0.0 or nx > 140.0 or ny < 22.0 or ny > 205.0:
            return

        bend = rnd.uniform(-0.07, 0.07)
        d = _curve_seg(x, y, nx, ny, bend)
        target.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width:.2f}" stroke-linecap="round"/>')
        new_trail = trail + [(nx, ny)]

        if not is_ghost and depth in (3, 4) and 28.0 <= nx <= 66.0 and 126.0 <= ny <= 172.0:
            pivots.append((nx, ny, angle_deg, new_trail))

        if depth == 1:
            if not is_ghost and rnd.random() < 0.42:
                r = rnd.uniform(0.75, 1.05)
                dot_c = cream if rnd.random() < 0.35 else ink
                node_parts.append(f'<circle cx="{nx:.2f}" cy="{ny:.2f}" r="{r:.2f}" fill="{dot_c}"/>')
            return

        left_delta = -rnd.uniform(16.0, 27.0)
        right_delta = rnd.uniform(15.0, 27.0)
        scale_l = rnd.uniform(0.74, 0.83)
        scale_r = rnd.uniform(0.72, 0.82)
        w_next = max(0.42, width * 0.71)

        grow(nx, ny, angle_deg + left_delta, length * scale_l, depth - 1, w_next, color, target, is_ghost, pivots, new_trail)
        if depth >= 3 or rnd.random() < 0.80:
            grow(nx, ny, angle_deg + right_delta, length * scale_r, depth - 1, w_next, color, target, is_ghost, pivots, new_trail)

    # 1. 底层米白「潜在可能性」次生分岔（轻盈错位，如未走出的平行路径）
    ghost_y = y_root + rnd.uniform(4.0, 7.5)
    grow(0.0, ghost_y, base_angle + rnd.uniform(9.0, 15.0), 39.0 + rnd.uniform(-2.0, 3.0), 4, 1.55,
         cream, ghost_parts, True, [], [(0.0, ghost_y)])
    grow(0.0, ghost_y, -6.0 + rnd.uniform(-4.0, 3.0), 31.0 + rnd.uniform(-2.0, 2.0), 3, 1.15,
         cream, ghost_parts, True, [], [(0.0, ghost_y)])

    # 2. 主体深墨控制论分岔树（更开阔舒展的左下至中右构图，稳住书脊双翼）
    pivots: list[tuple[float, float, float, list[tuple[float, float]]]] = []
    grow(0.0, y_root, base_angle, 38.0 + rnd.uniform(-2.0, 3.0), 5, 2.45, ink, ink_parts, False, pivots, [(0.0, y_root)])
    grow(0.0, y_root, -9.0 + rnd.uniform(-4.0, 4.0), 34.0 + rnd.uniform(-2.0, 3.0), 4, 1.65, ink, ink_parts, False, pivots, [(0.0, y_root)])

    # 3. Visual Incident：拾页红逃逸主枝，沿自然生长切线顺势加速伸入空白「余地」
    if pivots:
        # 挑一个角度偏右上、位于树冠外缘的优雅枢纽
        pivots.sort(key=lambda p: p[0] * 1.1 - p[1] * 0.35 - abs(p[2] + 45.0) * 0.4, reverse=True)
        px, py, p_ang, p_trail = pivots[0]
    else:
        px, py, p_ang = 44.0, 146.0, -42.0
        p_trail = [(0.0, y_root), (24.0, 168.0), (px, py)]

    # 从书脊沿主干内侧轻柔引出的细红脉（连贯到书脊 x=0，摊平时左右对称呼应）
    if len(p_trail) >= 2:
        red_parts.append(
            f'<path d="{_smooth_path(p_trail)}" fill="none" stroke="{red}" stroke-width="0.90" stroke-linecap="round"/>'
        )

    # 逃逸红枝采用自然平滑的渐细单向弧，破冠而出深入中上方开阔留白「余地」，增强 3 秒视觉反差
    ang0 = max(-72.0, min(-44.0, p_ang - rnd.uniform(10.0, 16.0)))
    seg1_len = rnd.uniform(32.0, 38.0)
    ang1 = ang0 - rnd.uniform(6.0, 12.0)
    x1 = px + math.cos(math.radians(ang1)) * seg1_len
    y1 = py + math.sin(math.radians(ang1)) * seg1_len

    seg2_len = rnd.uniform(30.0, 36.0)
    ang2 = ang1 + rnd.uniform(4.0, 10.0)   # 破冠后舒展探入空白核心，与右上刊名隔空对话
    x2 = x1 + math.cos(math.radians(ang2)) * seg2_len
    y2 = y1 + math.sin(math.radians(ang2)) * seg2_len
    if _in_safe_zone(x2, y2, pad=7.0):
        x2 = min(x2, 83.0)
        y2 = max(y2, 62.0)

    seg3_len = rnd.uniform(18.0, 23.0)
    ang3 = ang2 + rnd.uniform(3.0, 9.0)
    x3 = x2 + math.cos(math.radians(ang3)) * seg3_len
    y3 = y2 + math.sin(math.radians(ang3)) * seg3_len
    if _in_safe_zone(x3, y3, pad=6.0):
        ang3 = ang2 - 20.0
        x3 = x2 + math.cos(math.radians(ang3)) * (seg3_len * 0.85)
        y3 = y2 + math.sin(math.radians(ang3)) * (seg3_len * 0.85)

    # 逐段渐细的红枝，拥有真实树枝的笔触力学
    red_parts.append(f'<path d="{_curve_seg(px, py, x1, y1, -0.05)}" fill="none" stroke="{red}" stroke-width="1.80" stroke-linecap="round"/>')
    red_parts.append(f'<path d="{_curve_seg(x1, y1, x2, y2, -0.04)}" fill="none" stroke="{red}" stroke-width="1.25" stroke-linecap="round"/>')
    red_parts.append(f'<path d="{_curve_seg(x2, y2, x3, y3, -0.03)}" fill="none" stroke="{red}" stroke-width="0.78" stroke-linecap="round"/>')

    # 在空白区衍生出两枚克制的自主细红分岔（真正像走出属于自己的分岔树）
    for bx, by, ba, bl, bw in (
        (x1, y1, ang1 + rnd.uniform(22.0, 30.0), rnd.uniform(17.0, 22.0), 0.92),
        (x2, y2, ang2 - rnd.uniform(22.0, 32.0), rnd.uniform(13.0, 17.0), 0.68),
    ):
        ex = bx + math.cos(math.radians(ba)) * bl
        ey = by + math.sin(math.radians(ba)) * bl
        if not _in_safe_zone(ex, ey, pad=4.0) and 8.0 < ex < 130.0 and 24.0 < ey < 195.0:
            red_parts.append(f'<path d="{_curve_seg(bx, by, ex, ey, 0.05)}" fill="none" stroke="{red}" stroke-width="{bw:.2f}" stroke-linecap="round"/>')
            red_parts.append(f'<circle cx="{ex:.2f}" cy="{ey:.2f}" r="1.05" fill="{red}"/>')

    # 极克制的枢纽与梢端芽点（告别厚重靶心感，回归东方版画清雅气质）
    red_parts.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="1.85" fill="{cream}"/>')
    red_parts.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="1.00" fill="{red}"/>')
    red_parts.append(f'<circle cx="{x3:.2f}" cy="{y3:.2f}" r="1.55" fill="{red}"/>')
    node_parts.append(f'<circle cx="0.00" cy="{y_root:.2f}" r="2.20" fill="{ink}"/>')

    return ghost_parts + ink_parts + node_parts + red_parts


def _art_flow(rnd, sh: list[str]) -> list[str]:
    """flow：Tyler Hobbs 风格确定性流场。
    书脊 x=0 处切线严格水平，确保封底镜像摊平时跨书脊 C1 光滑连贯；
    整齐流动的深墨与米白流束贯通中下半部（顶部按流线自然走势成边界，不生硬腰斩），
    唯一一条拾页红轨迹顺波而出并在临界点平滑抬升，划出修长飞翼进入上方纯净空白「余地」。"""
    ink, cream, red = sh[0], sh[1], sh[2]
    parts: list[str] = []

    f1, g1, p1 = rnd.uniform(0.020, 0.032), rnd.uniform(0.012, 0.022), rnd.uniform(0.0, math.tau)
    f2, g2, p2 = rnd.uniform(0.014, 0.024), rnd.uniform(0.018, 0.028), rnd.uniform(0.0, math.tau)
    f3, p3 = rnd.uniform(0.010, 0.018), rnd.uniform(0.0, math.tau)
    a1, a2, a3 = rnd.uniform(0.20, 0.28), rnd.uniform(0.12, 0.19), rnd.uniform(0.06, 0.11)
    # 轻微向右下平缓倾斜的流势 + 右上安全区柔性绕流场，确保所有 seed 流线都如水绕石般自然流畅，无齐头截断
    drift = rnd.uniform(0.08, 0.15)

    def field_angle(x: float, y: float) -> float:
        raw = (drift
               + a1 * math.sin(x * f1 + y * g1 + p1)
               + a2 * math.cos(x * f2 - y * g2 + p2)
               + a3 * math.sin((x + y * 0.6) * f3 + p3))
        # 右上角柔和排斥：当流线靠近文字安全区下缘时平滑向下偏转绕过，绝不硬切
        if x > 58.0 and y < 138.0:
            push_x = min(1.0, (x - 58.0) / 42.0)
            push_y = min(1.0, (138.0 - y) / 34.0)
            raw = max(raw, 0.04) + 0.34 * push_x * push_y
        # tanh(x / 22) 保证在书脊 x=0 处切线严格水平，封底镜像无缝 C1 连续
        return max(-0.36, min(0.52, raw * math.tanh(x / 22.0)))

    top_y0 = rnd.uniform(100.0, 112.0)

    cell = 2.6
    min_dist_sq = 2.35 * 2.35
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

    def trace_from_spine(sy: float, step: float = 2.2, max_steps: int = 92) -> list[tuple[float, float]]:
        pts = [(0.0, sy)]
        x, y = 0.0, sy
        for _ in range(max_steps):
            th = field_angle(x, y)
            mx = x + math.cos(th) * (step * 0.5)
            my = y + math.sin(th) * (step * 0.5)
            th2 = field_angle(mx, my)
            nx = x + math.cos(th2) * step
            ny = y + math.sin(th2) * step
            if nx > 148.5 or ny > 208.5 or _in_safe_zone(nx, ny, pad=4.0):
                break
            if too_close(nx, ny):
                break
            pts.append((nx, ny))
            x, y = nx, ny
        return pts

    def trace_fill(sx: float, sy: float, step: float = 2.2, max_steps: int = 70) -> list[tuple[float, float]]:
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
                if nx < 0.0 or nx > 148.5 or ny > 208.5 or ny < top_y0 + nx * 0.14 or _in_safe_zone(nx, ny, pad=4.0):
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

    # 1. 核心：沿书脊 x=0 均匀播种，整条顺势流向右侧/底边（自然轮廓，无生硬截断）
    y_cur = top_y0
    while y_cur <= 206.0:
        sy = y_cur + rnd.uniform(-0.35, 0.35)
        if not too_close(0.0, sy):
            pts = trace_from_spine(sy)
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
        y_cur += 3.35

    # 极克制的收尾点睛：放在右下页边远处的自然流线落点（避开书脊，确保书脊 100% 纯净无双点）
    cream_dot_done = False
    ink_dot_done = False
    for sx in (52.0, 92.0, 122.0):
        yc = top_y0 + sx * 0.18 + 8.0
        while yc <= 205.0:
            if not too_close(sx, yc):
                pts = trace_fill(sx + rnd.uniform(-1.5, 1.5), yc + rnd.uniform(-0.8, 0.8))
                if len(pts) >= 12:
                    occupy(pts)
                    is_cream = (line_idx % 4 == 1)
                    if is_cream:
                        w = rnd.uniform(1.05, 1.45)
                        cream_lines.append(f'<path d="{_smooth_path(pts)}" fill="none" stroke="{cream}" stroke-width="{w:.2f}" stroke-linecap="round"/>')
                        if not cream_dot_done and 40.0 < pts[-1][0] < 142.0:
                            dot_marks.append(f'<circle cx="{pts[-1][0]:.2f}" cy="{pts[-1][1]:.2f}" r="1.10" fill="{cream}"/>')
                            cream_dot_done = True
                    else:
                        w = rnd.uniform(0.60, 0.96)
                        ink_lines.append(f'<path d="{_smooth_path(pts)}" fill="none" stroke="{ink}" stroke-width="{w:.2f}" stroke-linecap="round"/>')
                        if not ink_dot_done and 40.0 < pts[-1][0] < 142.0:
                            dot_marks.append(f'<circle cx="{pts[-1][0]:.2f}" cy="{pts[-1][1]:.2f}" r="1.05" fill="{ink}"/>')
                            ink_dot_done = True
                    line_idx += 1
            yc += 5.4

    # 兜底确保三色皆有实心 fill（放在右下底角流束内极不显眼处）
    if not ink_dot_done:
        dot_marks.append(f'<circle cx="141.00" cy="203.00" r="0.90" fill="{ink}"/>')
    if not cream_dot_done:
        dot_marks.append(f'<circle cx="136.00" cy="203.00" r="0.90" fill="{cream}"/>')

    # 3. Visual Incident：唯一一根拾页红逃逸线，先与主流并行，再划出一道修长从容的飞翼弧跃入空白
    y_red = top_y0 + rnd.uniform(16.0, 26.0)
    x_break = rnd.uniform(24.0, 34.0)
    red_pts = [(0.0, y_red)]
    rx, ry = 0.0, y_red
    step = 2.0
    climb_angle = -rnd.uniform(0.76, 0.88)
    for _ in range(92):
        base_th = field_angle(rx, ry)
        if rx < x_break:
            th = base_th
        else:
            t = min(1.0, (rx - x_break) / 26.0)
            s = t * t * (3.0 - 2.0 * t)
            th = base_th * (1.0 - s) + climb_angle * s
            # 飞入高空留白后优雅展平如鸟翼滑翔，停在刊名左侧的黄金视点
            if ry < 86.0:
                glide = min(1.0, (86.0 - ry) / 28.0)
                glide_s = glide * glide * (3.0 - 2.0 * glide)
                th = th * (1.0 - 0.68 * glide_s)
        nx = rx + math.cos(th) * step
        ny = ry + math.sin(th) * step
        if nx > 86.0 or ny < 48.0 or _in_safe_zone(nx, ny, pad=6.0):
            break
        red_pts.append((nx, ny))
        rx, ry = nx, ny

    parts.extend(cream_lines)
    parts.extend(ink_lines)
    parts.extend(dot_marks)
    if len(red_pts) >= 4:
        parts.append(f'<path d="{_smooth_path(red_pts)}" fill="none" stroke="{red}" stroke-width="1.85" stroke-linecap="round"/>')
        ex, ey = red_pts[-1]
        parts.append(f'<circle cx="{ex:.2f}" cy="{ey:.2f}" r="1.75" fill="{red}"/>')
    return parts


def _art_gridgap(rnd, sh: list[str]) -> list[str]:
    """gridgap：Vera Molnár 风格微扰动网格 + 视觉黄金区域大片「余地」留白。
    左缘以半缝贴合书脊，封底镜像无缝拼接为整张跨页网格；
    细锐线框与米白纸方交织，靠近留白边界渐生微扰并开口，空白内缘仅一枚拾页红方格轻巧脱队。"""
    ink, cream, red = sh[0], sh[1], sh[2]
    parts: list[str] = []

    step = 11.6
    size = 8.8
    gap = step - size          # 2.8mm
    x0 = gap * 0.5             # 1.4mm → 镜像后书脊两侧正好合为标准 2.8mm 网格缝
    y0 = 16.0                  # 与刊名 top:17mm 对齐
    cols, rows = 12, 16

    vc = rnd.uniform(3.4, 5.2)
    vr = rnd.uniform(5.2, 7.4)
    rx_void = rnd.uniform(2.4, 3.0)
    ry_void = rnd.uniform(2.7, 3.4)

    active: set[tuple[int, int]] = set()
    void_cells: list[tuple[int, int]] = []
    for c in range(cols):
        for r in range(rows):
            # 1. 右上刊名与日期安全区
            if c >= 7 and r <= 8:
                continue
            # 2. 顶部与右缘适度呼吸，避免厚重贴边
            if r == 0 and (c > 4 or rnd.random() < 0.50):
                continue
            if c == 11 and (r < 11 or rnd.random() < 0.45):
                continue
            if r == 15 and c >= 9 and rnd.random() < 0.35:
                continue
            # 3. 视觉黄金区域的「余地」天井
            d_ell = ((c - vc) / rx_void) ** 2 + ((r - vr) / ry_void) ** 2
            jitter = rnd.uniform(-0.18, 0.22)
            if d_ell + jitter < 1.0:
                void_cells.append((c, r))
                continue
            # 打通通往右上安全区的开放豁口，形成连贯负空间
            if c in (6, 7) and abs(r - vr) <= 1.7 and rnd.random() < 0.88:
                continue
            active.add((c, r))

    void_ref = void_cells or [(int(vc), int(vr))]
    cream_parts: list[str] = []
    ink_parts: list[str] = []
    ink_dot_budget = 3

    for c, r in sorted(active):
        min_d = min(math.hypot(c - uc, r - ur) for uc, ur in void_ref)
        disorder = max(0.0, 1.0 - min_d / 5.5)
        ang = rnd.uniform(-1.0, 1.0) * (1.2 + 9.0 * disorder)
        dx = rnd.uniform(-1.0, 1.0) * (0.20 + 1.25 * disorder)
        dy = rnd.uniform(-1.0, 1.0) * (0.20 + 1.25 * disorder)
        x = x0 + c * step + dx
        y = y0 + r * step + dy
        if x < 0.5 or _in_safe_zone(x + size, y, pad=1.0):
            continue
        cx, cy = x + size * 0.5, y + size * 0.5
        tf = f' transform="rotate({ang:.1f} {cx:.2f} {cy:.2f})"'

        roll = rnd.random()
        if roll < 0.21:
            # 米白实心纸片方格
            cream_parts.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{size:.2f}" height="{size:.2f}" fill="{cream}"{tf}/>')
            if ink_dot_budget > 0 and disorder < 0.45 and rnd.random() < 0.14:
                dot = 1.9
                ink_parts.append(
                    f'<rect x="{cx - dot * 0.5:.2f}" y="{cy - dot * 0.5:.2f}" width="{dot:.2f}" height="{dot:.2f}" fill="{ink}"{tf}/>'
                )
                ink_dot_budget -= 1
        elif roll < 0.38 and disorder > 0.35:
            # 面向「余地」敞开的 Vera Molnár 三边线框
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
            # 极克制的双层嵌套方格（建筑制图感，不繁复）
            ink_parts.append(
                f'<rect x="{x:.2f}" y="{y:.2f}" width="{size:.2f}" height="{size:.2f}" fill="none" stroke="{ink}" stroke-width="0.56"{tf}/>'
            )
            ins = 2.2
            ink_parts.append(
                f'<rect x="{x + ins:.2f}" y="{y + ins:.2f}" width="{size - 2 * ins:.2f}" height="{size - 2 * ins:.2f}" '
                f'fill="none" stroke="{ink}" stroke-width="0.44"{tf}/>'
            )
        else:
            # 锐利通透的单线空心方格
            ink_parts.append(
                f'<rect x="{x:.2f}" y="{y:.2f}" width="{size:.2f}" height="{size:.2f}" fill="none" stroke="{ink}" stroke-width="0.56"{tf}/>'
            )

    parts.extend(cream_parts)
    parts.extend(ink_parts)

    # Visual Incident：空白「余地」内唯一一组轻巧脱队的拾页红焦点
    candidates = [p for p in void_cells if 2 <= p[0] <= 6 and 4 <= p[1] <= 9]
    if candidates:
        candidates.sort(key=lambda p: abs(p[0] - (vc - 0.35)) + abs(p[1] - (vr + 0.35)))
        rc, rr = candidates[0]
    else:
        rc, rr = int(round(vc)), int(round(vr))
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
    parts.append(
        f'<rect x="{rx + size + 5.0:.2f}" y="{ry - 4.2:.2f}" width="2.80" height="2.80" fill="{cream}" '
        f'transform="rotate({-rang * 0.55:.1f} {rx + size + 6.4:.2f} {ry - 2.8:.2f})"/>'
    )
    # 保证 ink 至少有 1 个 fill（若前面 budget 未耗尽）
    if ink_dot_budget == 3:
        parts.append(f'<rect x="{x0 + 3.4:.2f}" y="{y0 + 15 * step + 3.4:.2f}" width="2.00" height="2.00" fill="{ink}"/>')
    return parts


def _art_compound(rnd, sh: list[str]) -> list[str]:
    """compound：每天 1% 复利潜伏期与临界跃迁的瑞士国际主义几何构成（致敬 Josef Müller-Brockmann）。
    无坐标轴、无柱状图、无阶梯；完全由以书脊 x=0 为对称轴的同心弧密疏相变与单道拾页红临界跃迁弧组成：
    内圈密集叠排（潜伏期每日 1% 静默蓄力），越过拾页红临界弧后半径按复利豁然跃升绽入开阔留白。"""
    ink, cream, red = sh[0], sh[1], sh[2]
    parts: list[str] = []

    # 同心弧圆心落在书脊 x=0 下半部 → 弧顶切线严格水平，封底镜像无缝合为完美跨页圆阵
    cy = 178.0 + rnd.uniform(-6.0, 5.0)
    span_bias = rnd.uniform(-5.0, 6.0)

    def arc_points(rad: float, start_deg: float, end_deg: float, n: int = 52) -> list[tuple[float, float]]:
        pts: list[tuple[float, float]] = []
        for k in range(n + 1):
            deg = start_deg + (end_deg - start_deg) * (k / n)
            ang = math.radians(deg)
            x = rad * math.cos(ang)
            y = cy + rad * math.sin(ang)
            if x < -0.1 or x > 140.0 or y < 24.0 or y > 206.0 or _in_safe_zone(x, y, pad=4.5):
                if len(pts) >= 4:
                    break
                continue
            pts.append((max(0.0, x), y))
        return pts

    # 1. 潜伏期密积带（10 道半径极缓递增的紧密同心弧，体现每天 1% 看似无变化却不断蓄力）
    r_latent = rnd.uniform(14.0, 17.5)
    latent_radii: list[float] = []
    delta = 2.0
    for i in range(10):
        latent_radii.append(r_latent)
        delta *= 1.15   # 每次增幅缓慢复利递增：2.0, 2.3, 2.65, 3.04 ...
        r_latent += delta

    for i, rad in enumerate(latent_radii):
        # 潜伏期弧扫角克制在约 95°~112°（书脊顶至左下底部），紧实蓄能
        end_deg = 12.0 + span_bias + (i * 0.8)
        pts = arc_points(rad, -90.0, end_deg)
        if len(pts) < 4:
            continue
        is_cream = (i in (2, 5, 8))
        col = cream if is_cream else ink
        sw = 1.45 if is_cream else (0.55 + 0.08 * i)
        parts.append(f'<path d="{_smooth_path(pts)}" fill="none" stroke="{col}" stroke-width="{sw:.2f}" stroke-linecap="butt"/>')

    # 2. 临界跃迁界：穿过潜伏带后，半径陡然复利炸开（4 道疏阔宏大的跃迁同心弧）
    r_crit = latent_radii[-1] + delta * 1.18
    leap_radii = []
    r_cur = r_crit
    step_leap = delta * 1.45
    for _ in range(4):
        step_leap *= 1.38
        r_cur += step_leap
        if r_cur > 142.0:
            break
        leap_radii.append(r_cur)

    for j, rad in enumerate(leap_radii):
        end_deg = 8.0 + span_bias - j * 6.0
        pts = arc_points(rad, -90.0, end_deg, n=64)
        if len(pts) < 4:
            continue
        is_cream = (j % 2 == 0)
        col = cream if is_cream else ink
        sw = (2.25 if j == 0 else 1.50) if is_cream else (1.55 if j == 1 else 0.72)
        parts.append(f'<path d="{_smooth_path(pts)}" fill="none" stroke="{col}" stroke-width="{sw:.2f}" stroke-linecap="butt"/>')

    # 3. 瑞士平面几何射线刻度（3 道极细辅助分度线，强调几何精确感与时间推进，无任何坐标轴/柱状图感）
    for deg in (-64.0 + rnd.uniform(-3.0, 3.0), -34.0 + rnd.uniform(-3.0, 3.0)):
        ang = math.radians(deg)
        r_in = latent_radii[0]
        r_out = leap_radii[min(1, len(leap_radii) - 1)] if leap_radii else r_crit + 18.0
        x1, y1 = r_in * math.cos(ang), cy + r_in * math.sin(ang)
        x2, y2 = r_out * math.cos(ang), cy + r_out * math.sin(ang)
        if not _in_safe_zone(x2, y2, pad=4.0):
            parts.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="{ink}" stroke-width="0.45"/>')

    # 4. Visual Incident：拾页红相变临界曲线 —— C1 切线连续、零尖角折返！
    # 从书脊 (0, cy - r_crit) 严格水平出发，沿临界圆弧顺滑蓄力，穿过相变切点后曲率平滑反转向右上跃升入开阔留白
    crit_deg = rnd.uniform(-62.0, -52.0)
    crit_pts = arc_points(r_crit, -90.0, crit_deg, n=28)
    if len(crit_pts) >= 4:
        tx0, ty0 = crit_pts[-1]
        # 在临界角 crit_deg 处，圆弧的切线方向为 crit_deg + 90°（约 +28°~+38°，轻微右下）
        th_cur = math.radians(crit_deg + 90.0)
        th_target = -rnd.uniform(0.84, 0.98)   # 约 -48°~-56°，顺畅跃升入中部偏右留白
        leap_pts = list(crit_pts)
        rx, ry = tx0, ty0
        step_r = 2.1
        for k in range(1, 36):
            t = min(1.0, k / 18.0)
            s = t * t * (3.0 - 2.0 * t)
            th = th_cur * (1.0 - s) + th_target * s
            # 接近跃升顶点时略微展平收势
            if k > 22:
                g = min(1.0, (k - 22) / 14.0)
                th = th * (1.0 - 0.30 * g)
            nx = rx + math.cos(th) * step_r
            ny = ry + math.sin(th) * step_r
            if nx > 88.0 or ny < 54.0 or _in_safe_zone(nx, ny, pad=6.0):
                break
            leap_pts.append((nx, ny))
            rx, ry = nx, ny

        parts.append(f'<path d="{_smooth_path(leap_pts)}" fill="none" stroke="{red}" stroke-width="2.05" stroke-linecap="round"/>')
        ex, ey = leap_pts[-1]
        # 临界相变点：一枚极小精致的米白圆点标定曲率反转的瞬间
        parts.append(f'<circle cx="{tx0:.2f}" cy="{ty0:.2f}" r="1.65" fill="{cream}"/>')
        # 跃升终点（福格模型积极情绪焦点）：一枚干脆利落的拾页红实心圆
        parts.append(f'<circle cx="{ex:.2f}" cy="{ey:.2f}" r="2.75" fill="{red}"/>')

    # 书脊核心的极小深墨半圆实心锚（稳住视觉轴心，也保证三色皆有实心 fill）
    parts.append(f'<circle cx="0.00" cy="{cy:.2f}" r="3.60" fill="{ink}"/>')
    parts.append(f'<circle cx="0.00" cy="{cy:.2f}" r="1.65" fill="{cream}"/>')
    return parts


def cover_art(seed: int, pal: dict, mirror: bool = False, motif: str = "fan", svg: str | None = None) -> str:
    """封面图案。motif：
    - fan：十张纸从左下角扇形展开；
    - stack：八张纸叠在左下；
    - scatter：十张纸散落下半页；
    - branch：递归/L-system 树状分岔，单一拾页红枝条走出空白余地；
    - flow：确定性流场平行轨迹，单一拾页红线条偏离主流逃逸到空白处；
    - gridgap：Vera Molnár 微扰动网格，在黄金区域留出「余地」大片空白；
    - compound：1% 复利潜伏期与临界跃迁的同心弧几何构成；
    - svg：自写片段。
    seed 做随机种子，同一期每次生成都一样。mirror=True 是封底：左右翻转，摊开来前后封面在书脊处拼起来。"""
    import random
    rnd = random.Random(int(seed))
    sh = pal["shapes"]
    parts = []
    if motif == "svg" and svg:
        body = svg
    elif motif == "branch":
        body = "".join(_art_branch(rnd, sh))
    elif motif == "flow":
        body = "".join(_art_flow(rnd, sh))
    elif motif == "gridgap":
        body = "".join(_art_gridgap(rnd, sh))
    elif motif == "compound":
        body = "".join(_art_compound(rnd, sh))
    elif motif == "stack":
        for i in range(8):
            x, y, a = 14 + i * 2.2 + rnd.uniform(-1, 1), 150 - i * 3.6 + rnd.uniform(-1, 1), rnd.uniform(-5, 5)
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="56" height="78" fill="{sh[i % 3]}" '
                         f'transform="rotate({a:.1f} {x + 28:.1f} {y + 39:.1f})"/>')
        body = "".join(parts)
    elif motif == "scatter":
        for i in range(10):
            x, y, a = rnd.uniform(4, 96), rnd.uniform(96, 168), rnd.uniform(-40, 40)
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="30" height="42" fill="{sh[i % 3]}" '
                         f'transform="rotate({a:.1f} {x + 15:.1f} {y + 21:.1f})"/>')
        body = "".join(parts)
    else:
        cx, cy, n, w, h = 26, 232, 10, 44, 150   # 扇子的轴心在页面左下角外面一点
        for i in range(n):
            a = -24 + i * (96 / (n - 1)) + rnd.uniform(-1.2, 1.2)
            parts.append(f'<rect x="{cx}" y="{cy - h}" width="{w}" height="{h}" fill="{sh[i % 3]}" '
                         f'fill-opacity="0.9" transform="rotate({a:.1f} {cx} {cy})"/>')
        body = "".join(parts)
    if mirror:
        body = f'<g transform="translate(148 0) scale(-1 1)">{body}</g>'
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 148 210" width="148mm" height="210mm">{body}</svg>'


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
    from weasyprint import HTML

    issue_dir = issue_dir or out_pdf.parent   # 译文、封面、插图都在期目录里；--out 另存时要单独给
    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(["html"]))
    tpl = env.get_template("issue.html")
    pieces = [_piece_view(p, books[p["book"]], translate.load(issue_dir, p, books[p["book"]]), issue_dir)
              for p in selection["pieces"]]
    cover = dict(config.get("cover") or {})
    date = str(selection["issue"]["date"])
    seed = int(cover.get("seed") or selection["issue"].get("number") or (int(re.sub(r"\D", "", date) or 1) % 9973))
    pal = palette(seed, config)
    motif, svg = cover.get("motif") or "fan", cover.get("svg")
    ctx = {"issue": selection["issue"], "pieces": pieces, "cfg": config, "fonts": (ROOT / "fonts").as_uri(),
           "F": FONT_COMBOS.get(config.get("fonts") or "B", FONT_COMBOS["B"]),
           "pal": pal, "cover": cover, "mast_font": MAST_FONTS.get(cover.get("mast") or "kai", "KaiTi"),
           "cover_svg": cover_art(seed, pal, motif=motif, svg=svg),
           "back_svg": cover_art(seed, pal, mirror=True, motif=motif, svg=svg),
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
