"""296×210 跨页封面工具（程序线 + 图像线）。

坐标系是一整幅 296×210（单位 mm）：
- 左半 x∈[0, 148] 是封底；
- 右半 x∈[148, 296] 是封面；
- 书脊在 x=148。

安全区与约束：
- 封面刊名与日期安全区：x∈[252, 288], y∈[10, 100]；
- 封底落款安全区：x∈[8, 44], y∈[10, 48]；
- 书脊带 x∈[140, 156]：背景和连续线条可自然穿过，关键小物件不落在此处。

模块级仅依赖标准库；PIL 在 image_pages() 内部按需导入。
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
from pathlib import Path

INK = "#1E1D1A"
CREAM = "#FBF8F1"
RED = "#D94F2B"
DEFAULT_COLORS = [INK, CREAM, RED]
MOTIFS = ("flow", "gridgap", "branch")

_SVG_TAG_RE = re.compile(r"</?svg\b[^>]*>", re.I | re.S)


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


def _art_branch(rnd: random.Random, sh: list[str]) -> list[str]:
    """branch（296×210 整幅跨页非镜像）：控制论树状分岔（L-system / 递归分支）。
    从封底左下扎根，主干携底层浅色潜在可能性枝桠向右上方生长并优雅越过书脊（x=148），
    进入封面后深色主冠在下半部舒展收束；唯一一条强调色主枝在封面侧枢纽（远离书脊带）
    沿主干切线顺势加速破冠而出，以舒展单向弧伸入封面中上部开阔空白。"""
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

    def grow(
        x: float,
        y: float,
        angle_deg: float,
        length: float,
        depth: int,
        width: float,
        color: str,
        target: list[str],
        is_ghost: bool,
    ) -> None:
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
            if (
                not is_ghost
                and rnd.random() < 0.36
                and not _in_spine_band(nx, pad=2.5)
                and not _in_safe_zone(nx, ny, pad=5.0)
            ):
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

    # 2. 底层浅色「潜在可能性」次生主干与分岔（错位伴行跨过书脊）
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

    # 3. 主体深色跨页主干与分岔树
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

    # 封面侧枝（在封面下半部舒展托底，给中上部让出清澈空白）
    grow(p4[0], p4[1], 18.0 + rnd.uniform(-8.0, 9.0), rnd.uniform(28.0, 36.0), 4, 1.45, ink, ink_parts, False)
    grow(p5[0], p5[1], -4.0 + rnd.uniform(-8.0, 9.0), rnd.uniform(26.0, 34.0), 3, 1.25, ink, ink_parts, False)
    grow(p5[0], p5[1], 32.0 + rnd.uniform(-8.0, 8.0), rnd.uniform(24.0, 30.0), 3, 1.15, ink, ink_parts, False)

    # 4. Visual Incident：细强调脉随主干自封底越过书脊，在封面侧枢纽顺主干切线弧上扬伸入空白
    px, py = p4
    red_vein = [(x, y + 1.35) for x, y in trunk[:5]]
    red_parts.append(
        f'<path d="{_smooth_path(red_vein)}" fill="none" stroke="{red}" stroke-width="0.92" stroke-linecap="round"/>'
    )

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

    red_parts.append(f'<path d="{_curve_seg(px, py, x1, y1, 0.08)}" fill="none" stroke="{red}" stroke-width="1.90" stroke-linecap="round"/>')
    red_parts.append(f'<path d="{_curve_seg(x1, y1, x2, y2, 0.05)}" fill="none" stroke="{red}" stroke-width="1.35" stroke-linecap="round"/>')
    red_parts.append(f'<path d="{_curve_seg(x2, y2, x3, y3, -0.04)}" fill="none" stroke="{red}" stroke-width="0.88" stroke-linecap="round"/>')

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


def _art_flow(rnd: random.Random, sh: list[str]) -> list[str]:
    """flow（296×210 整幅跨页非镜像）：Tyler Hobbs 风格确定性流场。
    C2 光滑无折痕流场从封底左缘一路贯穿两页、自然跨过书脊（x=148）奔向封面右下方；
    唯一一条强调色线居于流束上缘同行，过脊进入封面后平滑划出修长飞翼弧逸入中上部空白。"""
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
        raw = (
            drift
            + a1 * math.sin(x * f1 + y * g1 + p1)
            + a2 * math.cos(x * f2 - y * g2 + p2)
            + a3 * math.sin((x + y * 0.5) * f3 + p3)
        )
        # C2 平滑安全区绕流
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

    # 1. Visual Incident：唯一强调色线居于上缘流束，自封底同行越过书脊，进入封面后舒展滑翔入中上部空白
    y_red = top_y0 + rnd.uniform(7.0, 12.0)
    x_break = rnd.uniform(158.0, 172.0)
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

    # 2. 沿封底左缘播种，贯通封底与封面两页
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

    # 3. 沿跨页若干断面补种流畅填束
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


def _art_gridgap(rnd: random.Random, sh: list[str]) -> list[str]:
    """gridgap（296×210 整幅跨页非镜像）：Vera Molnár 风格微扰动网格铺满两页，
    封底呈平静有序的网格矩阵，大块空洞落在封面页并与右上刊名区自然贯通，
    空洞内缘仅一枚强调色方格轻巧脱队。"""
    ink, cream, red = sh[0], sh[1], sh[2]
    parts: list[str] = []

    step = 11.4
    size = 8.4
    cols, rows = 24, 16
    x0 = 12.7   # 第 11 列右缘 146.5、第 12 列左缘 149.5 → 书脊 x=148.0 恰好在网格缝正中
    y0 = 15.5

    vc = rnd.uniform(15.6, 17.4)
    vr = rnd.uniform(5.2, 7.0)
    rx_void = rnd.uniform(2.7, 3.2)
    ry_void = rnd.uniform(2.9, 3.5)

    active: set[tuple[int, int]] = set()
    void_cells: list[tuple[int, int]] = []
    for c in range(cols):
        for r in range(rows):
            if c <= 3 and r <= 3:
                continue
            if c >= 20 and r <= 7:
                continue
            if r == 0 and (c in (4, 19) or rnd.random() < 0.42):
                continue
            if c == 0 and r <= 5 and rnd.random() < 0.45:
                continue
            if c == 23 and (r < 10 or rnd.random() < 0.40):
                continue
            if r == 15 and (c <= 1 or c >= 21) and rnd.random() < 0.35:
                continue
            d_ell = ((c - vc) / rx_void) ** 2 + ((r - vr) / ry_void) ** 2
            jitter = rnd.uniform(-0.16, 0.20)
            if c >= 12 and d_ell + jitter < 1.0:
                void_cells.append((c, r))
                continue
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
            if (
                ink_dot_budget > 0
                and disorder < 0.40
                and c not in (11, 12)
                and not _in_spine_band(cx, pad=2.0)
                and rnd.random() < 0.14
            ):
                dot = 1.9
                ink_parts.append(
                    f'<rect x="{cx - dot * 0.5:.2f}" y="{cy - dot * 0.5:.2f}" width="{dot:.2f}" height="{dot:.2f}" fill="{ink}"{tf}/>'
                )
                ink_dot_budget -= 1
        elif roll < 0.38 and disorder > 0.32:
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

    # Visual Incident：封面大空洞内唯一一枚轻巧脱队的强调色主角（严格避开书脊带与右上安全区）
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


def _strip_outer_svg(body: str) -> str:
    """若输入外层包了一整个 <svg ...>...</svg> 根标签，剥离外层保留内部元素；兄弟多 <svg> 或纯片段原样返回。"""
    s = re.sub(r"^\s*<\?xml[^>]*\?>\s*", "", body).strip()
    if not s:
        return body
    m_open = re.match(r"^<svg\b[^>]*>", s, re.I | re.S)
    if not m_open:
        return body
    open_tag = m_open.group(0)
    if open_tag.endswith("/>") and m_open.end() == len(s):
        return ""
    m_close = re.search(r"</svg\s*>$", s, re.I)
    if not m_close:
        return body
    depth = 0
    for m in _SVG_TAG_RE.finditer(s):
        tok = m.group(0)
        if tok.startswith("</"):
            depth -= 1
            if depth == 0:
                if m.end() == len(s):
                    return s[m_open.end():m.start()].strip()
                return body
        elif not tok.endswith("/>"):
            depth += 1
    return body


def split_svg(body: str) -> tuple[str, str]:
    """将 296×210 跨页 SVG 内部片段拆成 (front, back) 两张完整 A5 SVG。

    - front：viewBox="148 0 148 210"（右半封面）
    - back：viewBox="0 0 148 210"（左半封底）
    若传入的 body 外层自带一个根 <svg ...>...</svg>，会自动剥离外层标签取内部元素。
    """
    inner = _strip_outer_svg(body)
    front = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="148 0 148 210" width="148mm" height="210mm">{inner}</svg>'
    back = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 148 210" width="148mm" height="210mm">{inner}</svg>'
    return front, back


def generate(motif: str, seed: int, colors: list[str] | None = None) -> str:
    """生成 296×210 跨页 SVG 内部元素片段。

    - motif：支持 "flow"、"gridgap"、"branch"（其他抛 ValueError）；
    - seed：整数随机种子，输出 100% 确定；
    - colors：[深色, 浅色, 强调色]，默认 ["#1E1D1A", "#FBF8F1", "#D94F2B"]。
    """
    if motif not in MOTIFS:
        raise ValueError(f"不支持的 motif：{motif!r}（可选：{'、'.join(MOTIFS)}）")
    sh = list(DEFAULT_COLORS) if colors is None else list(colors)
    if len(sh) < 3:
        raise ValueError(f"colors 需要 3 个颜色 [深色, 浅色, 强调色]，收到 {len(sh)} 个")
    sh = sh[:3]
    rnd = random.Random(int(seed))
    if motif == "flow":
        return "".join(_art_flow(rnd, sh))
    if motif == "gridgap":
        return "".join(_art_gridgap(rnd, sh))
    return "".join(_art_branch(rnd, sh))


def image_pages(
    src: Path,
    cache_dir: Path,
    focus: float = 0.5,
    focus_y: float = 0.5,
) -> dict:
    """将无字横幅跨页图按 296:210 裁切并平分为左右两半（左=封底 back、右=封面 front）存入 cache_dir。

    - focus / focus_y ∈ [0, 1] 控制宽高比不一致时的裁切重心（默认居中 0.5）；
    - ppi 为单半页（148mm×210mm，即 5.8268in×8.2677in）在宽、高方向有效分辨率的较小值；
    - field 取裁切后跨页图四周 3% 边带像素的中位 RGB 颜色（#RRGGBB），用作 @page 背景色；
    - 缓存键包含源文件路径、mtime、size 与 focus / focus_y，变动时自动重新切图。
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

    ppi_x = half_w / (148.0 / 25.4)
    ppi_y = crop_h / (210.0 / 25.4)
    ppi = round(min(ppi_x, ppi_y), 1)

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


def markup(kind: str, side: str, svg: str = "") -> str:
    """生成写入 封面.html / 封底.html 的 HTML 片段（含 Jinja 刊名/日期/落款标记）。

    - kind："program" | "image"
    - side："front" | "back"
    """
    if kind not in ("program", "image"):
        raise ValueError(f"不支持的 kind：{kind!r}（可选：program、image）")
    if side not in ("front", "back"):
        raise ValueError(f"不支持的 side：{side!r}（可选：front、back）")

    if kind == "program":
        art = svg
    else:
        art = '<img class="art" src="{{ art.front }}" alt="">' if side == "front" else '<img class="art" src="{{ art.back }}" alt="">'

    if side == "front":
        return (
            f"{art}\n"
            '<div class="mast"><div>{{ cfg.name[0] }}</div><div>{{ cfg.name[1:] }}</div></div>\n'
            '<div class="date"><span>{{ cn_date[0] }}</span><span>{{ cn_date[1] }}</span></div>\n'
        )
    return (
        f"{art}\n"
        '<div class="colophon"><span>{{ cfg.name }}</span><span>{{ cn_date[0] }}</span><span>{{ cn_date[1] }}</span></div>\n'
    )
