#!/usr/bin/env python3
"""拾页第二轮封面改造自测脚本：
1. 全 motif × seed 1–20 确定性一致；
2. flow / gridgap / branch 不含 opacity / gradient / filter，仅用 pal["shapes"] 颜色，
   且严格满足双安全区与书脊带关键小物件约束；
3. flow / gridgap / branch 的封底不是封面的简单左右镜像；
4. fan 的 cover_art(mirror=False/True) 与旧版（git show 087af3e:zine/render.py）几何输出完全等价；
5. motif="svg" 支持 spread_svg 优先（整幅不镜像）与 svg 向后兼容（镜像）；
6. cover_image_pages 对 3:2 测试图输出左右两半 148:210（误差 ±1px）、合理 ppi 与 field，且 focus 变更触发重新切图。
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zine.render import (  # noqa: E402
    PALETTES,
    cn_date,
    cover_art,
    cover_image_pages,
    cover_pages,
    cover_spread,
    palette,
)

ALL_MOTIFS = ("fan", "stack", "scatter", "flow", "gridgap", "branch")
SPREAD_MOTIFS = ("flow", "gridgap", "branch")


def _parse_svg(svg_str: str) -> ET.Element:
    return ET.fromstring(svg_str)


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1]


def _extract_points_from_elem(el: ET.Element) -> list[tuple[float, float]]:
    """提取 SVG 元素（path / circle / rect）的关键坐标点，用于几何检查与非镜像判定。"""
    tag = _strip_ns(el.tag)
    pts: list[tuple[float, float]] = []
    if tag == "circle":
        pts.append((float(el.attrib["cx"]), float(el.attrib["cy"])))
    elif tag == "rect":
        x, y = float(el.attrib["x"]), float(el.attrib["y"])
        w, h = float(el.attrib["width"]), float(el.attrib["height"])
        pts.extend([(x, y), (x + w, y), (x, y + h), (x + w, y + h)])
    elif tag == "path":
        nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", el.attrib.get("d", ""))]
        for i in range(0, len(nums) - 1, 2):
            pts.append((nums[i], nums[i + 1]))
    return pts


def test_determinism_and_structure() -> None:
    for pal in PALETTES:
        for motif in ALL_MOTIFS:
            for seed in range(1, 21):
                f1, b1 = cover_pages(seed, pal, motif=motif)
                f2, b2 = cover_pages(seed, pal, motif=motif)
                assert f1 == f2 and b1 == b2, f"非确定性：{motif} seed={seed}"
                assert 'viewBox="148 0 148 210"' in f1
                assert 'viewBox="0 0 148 210"' in b1
                assert 'width="148mm" height="210mm"' in f1
                assert 'width="148mm" height="210mm"' in b1
                # 验证是合法 XML 且使用同一份 body
                body_f = f1.split(">", 1)[1].rsplit("</svg>", 1)[0]
                body_b = b1.split(">", 1)[1].rsplit("</svg>", 1)[0]
                assert body_f == body_b, f"cover_pages 未共享同一份 body：{motif} seed={seed}"
                _parse_svg(f1)
                _parse_svg(b1)
    print(f"[PASS] 1. 全 motif ({len(ALL_MOTIFS)}) × 调色板 ({len(PALETTES)}) × seed 1–20 确定性与 SVG 结构一致")


def test_spread_motifs_constraints() -> None:
    for motif in SPREAD_MOTIFS:
        pal = palette(1, {"cover": {"palette": "芥末黄"}})
        allowed_colors = {c.upper() for c in pal["shapes"]}
        red = pal["shapes"][2].upper()
        for seed in range(1, 21):
            body = cover_spread(seed, pal, motif=motif)
            low = body.lower()
            assert 'opacity="0.' not in low and "opacity=" not in low, f"{motif} seed={seed} 含 opacity"
            assert "gradient" not in low, f"{motif} seed={seed} 含 gradient"
            assert "filter" not in low, f"{motif} seed={seed} 含 filter"

            # 所有显式色值均必须来自 pal["shapes"]
            colors = {c.upper() for c in re.findall(r'#[0-9A-Fa-f]{6}', body)}
            assert colors <= allowed_colors, f"{motif} seed={seed} 使用了调色板外的颜色：{colors - allowed_colors}"
            assert red in colors, f"{motif} seed={seed} 缺少拾页红点睛"

            root = _parse_svg(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 296 210">{body}</svg>')
            left_pts: list[tuple[float, float]] = []
            right_pts: list[tuple[float, float]] = []
            for el in root:
                tag = _strip_ns(el.tag)
                fill = (el.attrib.get("fill") or "").upper()
                stroke = (el.attrib.get("stroke") or "").upper()
                pts = _extract_points_from_elem(el)

                # 检查安全区（封面右上 x∈[252,288] y∈[10,100]，封底左上 x∈[8,44] y∈[10,48]）
                for x, y in pts:
                    assert not (252.0 <= x <= 288.0 and 10.0 <= y <= 100.0), (
                        f"{motif} seed={seed} 元素侵入封面安全区：({x:.1f}, {y:.1f}) in {ET.tostring(el, encoding='unicode')[:80]}"
                    )
                    assert not (8.0 <= x <= 44.0 and 10.0 <= y <= 48.0), (
                        f"{motif} seed={seed} 元素侵入封底安全区：({x:.1f}, {y:.1f}) in {ET.tostring(el, encoding='unicode')[:80]}"
                    )
                    if x < 148.0:
                        left_pts.append((round(x, 1), round(y, 1)))
                    elif x > 148.0:
                        right_pts.append((round(x, 1), round(y, 1)))

                # 检查书脊带 x∈[140,156] 不落关键小物件（圆点、红方格、红线端点）
                if tag == "circle":
                    cx = float(el.attrib["cx"])
                    assert not (140.0 <= cx <= 156.0), f"{motif} seed={seed} 圆点落在书脊带 cx={cx}"
                if tag == "rect" and fill == red:
                    rx = float(el.attrib["x"])
                    rw = float(el.attrib["width"])
                    assert not (rx + rw >= 140.0 and rx <= 156.0), f"{motif} seed={seed} 拾页红主角落在书脊带 x={rx}"
                if tag == "path" and stroke == red and pts:
                    ex, ey = pts[-1]
                    assert not (140.0 <= ex <= 156.0), f"{motif} seed={seed} 红线端点落在书脊带 ex={ex}"
                    assert ex > 156.0, f"{motif} seed={seed} 红线端点未伸入封面页 ex={ex}"

            # 确认非镜像：右半点集镜像到左半后与左半点集显著不同
            mirrored_right = {(round(296.0 - x, 1), y) for x, y in right_pts}
            left_set = set(left_pts)
            assert left_set and mirrored_right, f"{motif} seed={seed} 某一页为空"
            overlap = len(left_set & mirrored_right) / max(1, len(left_set | mirrored_right))
            assert overlap < 0.25, f"{motif} seed={seed} 左右两页疑似镜像（重合率 {overlap:.2%}）"
    print(f"[PASS] 2. flow/gridgap/branch × seed 1–20 无透明渐变滤镜、颜色纯净、双安全区与书脊带合规、严格非镜像")


def test_fan_backward_compatibility() -> None:
    old_src = subprocess.check_output(
        ["git", "-C", str(ROOT), "show", "087af3e:zine/render.py"],
        text=True,
    )
    # 从旧版源码提取 cover_art 及其依赖（不触发旧版 weasyprint 等导入）
    old_ns: dict = {}
    exec(
        "import math, random\n"
        + old_src[old_src.index("INK, CREAM, RED"):old_src.index("\ndef cn_date(")],
        old_ns,
    )
    old_cover_art = old_ns["cover_art"]
    pal = palette(2, {"cover": {"palette": "芥末黄"}})

    for seed in (2, 1, 7, 19):
        old_front = _parse_svg(old_cover_art(seed, pal, mirror=False, motif="fan"))
        old_back = _parse_svg(old_cover_art(seed, pal, mirror=True, motif="fan"))

        new_front = _parse_svg(cover_art(seed, pal, mirror=False, motif="fan"))
        new_back = _parse_svg(cover_art(seed, pal, mirror=True, motif="fan"))

        assert new_front.attrib["viewBox"] == "148 0 148 210"
        assert new_back.attrib["viewBox"] == "0 0 148 210"

        # 在新 front 中，x="148" 的嵌套 svg 对应封面可见区 [148, 296]
        nested_front = [el for el in new_front if _strip_ns(el.tag) == "svg" and el.attrib.get("x") == "148"]
        assert len(nested_front) == 1
        old_front_rects = [el.attrib for el in old_front if _strip_ns(el.tag) == "rect"]
        new_front_rects = [el.attrib for el in nested_front[0] if _strip_ns(el.tag) == "rect"]
        assert old_front_rects == new_front_rects, f"fan seed={seed} front 几何与旧版不一致"
        assert all(r.get("fill-opacity") == "0.9" for r in new_front_rects)

        # 在新 back 中，x="0" 的嵌套 svg 对应封底可见区 [0, 148]，内部 g transform 与旧版一致
        nested_back = [el for el in new_back if _strip_ns(el.tag) == "svg" and el.attrib.get("x") == "0"]
        assert len(nested_back) == 1
        old_g = old_back[0]
        new_g = nested_back[0][0]
        assert old_g.attrib == new_g.attrib == {"transform": "translate(148 0) scale(-1 1)"}
        old_back_rects = [el.attrib for el in old_g if _strip_ns(el.tag) == "rect"]
        new_back_rects = [el.attrib for el in new_g if _strip_ns(el.tag) == "rect"]
        assert old_back_rects == new_back_rects, f"fan seed={seed} back 几何与旧版不一致"
    print("[PASS] 3. fan cover_art(mirror=False/True) 与旧版 087af3e 几何输出 100% 等价")


def test_svg_spread_and_legacy() -> None:
    pal = palette(1, {"cover": {"palette": "灰绿"}})
    # 给了 spread_svg 时优先用它，不做镜像
    s = cover_spread(1, pal, motif="svg", svg='<circle cx="20" cy="20" r="5"/>', spread_svg='<rect x="10" y="10" width="276" height="190"/>')
    assert s == '<rect x="10" y="10" width="276" height="190"/>'
    # 只给 svg 时做镜像
    s2 = cover_spread(1, pal, motif="svg", svg='<circle cx="20" cy="20" r="5"/>')
    assert 'scale(-1 1)' in s2 and '<circle cx="20" cy="20" r="5"/>' in s2
    print("[PASS] 4. motif='svg' 的 spread_svg 优先（不镜像）与 svg 镜像兼容正常")


def test_cover_image_pages() -> None:
    from PIL import Image, ImageDraw

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        # 生成一张 3:2 测试图（3000×2000px，暖米底 #EFE9DC，左右两半画不同颜色网格以验证裁切和 focus）
        w, h = 3000, 2000
        im = Image.new("RGB", (w, h), (239, 233, 220))  # #EFE9DC
        draw = ImageDraw.Draw(im)
        for gx in range(180, w - 180, 120):
            draw.line([(gx, 140), (gx, h - 140)], fill=(40, 40, 40), width=4)
        for gy in range(140, h - 140, 120):
            draw.line([(180, gy), (w - 180, gy)], fill=(40, 40, 40), width=4)
        # 在靠左偏内放一块红块，靠右偏内放一块绿块，用来检验 focus 移动
        draw.rectangle([220, 900, 340, 1100], fill=(217, 79, 43))
        draw.rectangle([w - 340, 900, w - 220, 1100], fill=(31, 61, 43))

        src = td_path / "test-spread.png"
        im.save(src)
        cache_dir = td_path / "cache"

        res = cover_image_pages(src, cache_dir, focus=0.5, focus_y=0.5)
        assert res["front"].exists() and res["back"].exists()
        assert res["front"] != res["back"]

        fw, fh = Image.open(res["front"]).size
        bw, bh = Image.open(res["back"]).size
        assert (fw, fh) == (bw, bh), f"左右两半尺寸不一致：{(fw, fh)} vs {(bw, bh)}"
        expected_w = fh * (148.0 / 210.0)
        assert abs(fw - expected_w) <= 1.0, f"单页宽高比偏离 148:210：{fw}×{fh} (期望宽 {expected_w:.2f})"

        expected_ppi = min(fw / (148.0 / 25.4), fh / (210.0 / 25.4))
        assert abs(res["ppi"] - round(expected_ppi, 1)) <= 0.2
        assert 235.0 <= res["ppi"] <= 250.0, f"ppi 超出预期：{res['ppi']}"
        assert res["field"] == "#EFE9DC", f"边缘中位采样色不对：{res['field']}"

        # 同参数命中缓存
        res_cached = cover_image_pages(src, cache_dir, focus=0.5, focus_y=0.5)
        assert res_cached["front"] == res["front"] and res_cached["back"] == res["back"]

        # 修改 focus 必须重新切图且得到不同像素内容
        res_left = cover_image_pages(src, cache_dir, focus=0.0, focus_y=0.5)
        res_right = cover_image_pages(src, cache_dir, focus=1.0, focus_y=0.5)
        assert res_left["front"] != res["front"] and res_right["front"] != res_left["front"]
        assert list(Image.open(res_left["back"]).getdata())[:200] != list(Image.open(res_right["back"]).getdata())[:200] or (
            Image.open(res_left["back"]).tobytes() != Image.open(res_right["back"]).tobytes()
        )
    print(f"[PASS] 5. cover_image_pages 3:2 裁切 ({fw}×{fh}px, ppi={res['ppi']}, field={res['field']}) 与缓存/focus 重切正常")


def test_schema_no_compound() -> None:
    schema = json.loads((ROOT / "interfaces" / "schemas" / "cover.schema.json").read_text(encoding="utf-8"))
    motifs = schema["properties"]["motif"]["enum"]
    assert "compound" not in motifs
    assert set(motifs) == {"fan", "stack", "scatter", "flow", "gridgap", "branch", "svg"}
    assert schema["properties"]["mode"]["enum"] == ["program", "image"]
    for k in ("mode", "image", "focus", "focus_y", "ink", "spread_svg"):
        assert k in schema["properties"], f"schema 缺少字段 {k}"
    print("[PASS] 6. cover.schema.json 字段完整且已移除 compound")


def main() -> None:
    test_determinism_and_structure()
    test_spread_motifs_constraints()
    test_fan_backward_compatibility()
    test_svg_spread_and_legacy()
    test_cover_image_pages()
    test_schema_no_compound()
    print("ALL TESTS PASSED")


if __name__ == "__main__":
    main()
