#!/usr/bin/env python3
"""独立封面/封底预览与高清晰 PNG 渲染脚本（不依赖 weasyprint / cairosvg / jinja2）。

完全复用 templates/issue.html 中的封面与封底 CSS 数值，调用 zine/render.py 的 cover_art 生成 SVG，
再通过系统 headless Chrome 渲染为 2x 高清 PNG。

用法示例：
  python3 scripts/cover_preview.py --motif branch --palette 灰绿 --seed 7 --out /tmp/branch_s7.png
  python3 scripts/cover_preview.py --motif flow --palette 芥末黄 --seed 3 --spread --out /tmp/flow_spread.png
  python3 scripts/cover_preview.py --batch-dir /Users/fargobox/shiye-cover-lab/prog-generative
"""
from __future__ import annotations

import argparse
import ast
import math
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

MAST_CSS_FONTS = {
    "kai": '"STKaiti", "Kai", "Kaiti SC", serif',
    "song": '"Songti SC", "STSong", serif',
    "hei": '"PingFang SC", "Hiragino Sans GB", "Heiti SC", sans-serif',
}


def _load_render_primitives():
    """优先直接导入 zine.render；若环境缺少 jinja2 等可选依赖，则从 zine/render.py 安全加载纯标准库封面函数。"""
    sys.path.insert(0, str(ROOT))
    try:
        from zine.render import PALETTES, cn_date, cover_art, palette
        return PALETTES, cn_date, cover_art, palette
    except Exception:
        src = (ROOT / "zine" / "render.py").read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(ROOT / "zine" / "render.py"))
        wanted = {
            "INK", "CREAM", "RED", "PALETTES", "MAST_FONTS",
            "palette", "cn_date", "cover_art",
            "_in_safe_zone", "_smooth_path", "_curve_seg",
            "_art_branch", "_art_flow", "_art_gridgap", "_art_compound",
        }
        selected = []
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in wanted:
                selected.append(node)
            elif isinstance(node, ast.Assign):
                names = set()
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        names.add(t.id)
                    elif isinstance(t, ast.Tuple):
                        names.update(el.id for el in t.elts if isinstance(el, ast.Name))
                if names & wanted:
                    selected.append(node)
        mod = ast.Module(body=selected, type_ignores=[])
        ast.fix_missing_locations(mod)
        ns = {"math": math, "random": random, "re": re, "Path": Path}
        exec(compile(mod, str(ROOT / "zine" / "render.py"), "exec"), ns)
        return ns["PALETTES"], ns["cn_date"], ns["cover_art"], ns["palette"]


PALETTES, cn_date, cover_art, palette_fn = _load_render_primitives()


def build_html(
    *,
    title: str,
    date: str,
    seed: int,
    pal: dict,
    motif: str,
    mast: str = "kai",
    series: str = "",
    spread: bool = False,
    svg: str | None = None,
) -> str:
    """生成与 templates/issue.html 封面/封底 CSS 精确一致的独立 HTML。"""
    y_cn, m_cn = cn_date(date)
    mast_family = MAST_CSS_FONTS.get(mast, MAST_CSS_FONTS["kai"])
    cover_svg = cover_art(seed, pal, mirror=False, motif=motif, svg=svg)
    back_svg = cover_art(seed, pal, mirror=True, motif=motif, svg=svg) if spread else ""
    series_html = f'<div class="series">{series}</div>' if series else ""

    if spread:
        body_inner = f"""
<main class="spread">
  <section class="backcover">{back_svg}
    <div class="colophon"><span>{title}</span><span>{y_cn}</span><span>{m_cn}</span></div>
  </section>
  <section class="cover">{cover_svg}
    <div class="mast"><div>{title[0]}</div><div>{title[1:]}</div></div>
    {series_html}
    <div class="date"><span>{y_cn}</span><span>{m_cn}</span></div>
  </section>
</main>"""
        page_w = "296mm"
    else:
        body_inner = f"""
<section class="cover">{cover_svg}
  <div class="mast"><div>{title[0]}</div><div>{title[1:]}</div></div>
  {series_html}
  <div class="date"><span>{y_cn}</span><span>{m_cn}</span></div>
</section>"""
        page_w = "148mm"

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{title} {y_cn}{m_cn} ({motif} s={seed})</title>
<style>
* {{ box-sizing: border-box; }}
html, body {{
  margin: 0;
  padding: 0;
  width: {page_w};
  height: 210mm;
  overflow: hidden;
  background: {pal["field"]};
}}
.spread {{
  display: flex;
  width: 296mm;
  height: 210mm;
  background: {pal["field"]};
}}
.cover {{
  position: relative;
  width: 148mm;
  height: 210mm;
  overflow: hidden;
  background: {pal["field"]};
  color: {pal["ink"]};
  flex-shrink: 0;
}}
.cover svg {{
  position: absolute;
  left: 0;
  top: 0;
  width: 148mm;
  height: 210mm;
  display: block;
}}
.cover .mast {{
  position: absolute;
  right: 16mm;
  top: 17mm;
  font: 400 58pt/1.08 {mast_family};
  text-align: center;
}}
.cover .series {{
  position: absolute;
  right: 16mm;
  top: 66mm;
  width: 20mm;
  text-align: center;
  font: 500 7.5pt/1.6 "PingFang SC", "Hiragino Sans GB", sans-serif;
  letter-spacing: .25em;
}}
.cover .date {{
  position: absolute;
  right: 16mm;
  top: 78mm;
  width: 20mm;
  text-align: center;
  font: 8pt/1.9 "Songti SC", "STSong", serif;
  letter-spacing: .1em;
}}
.cover .date span {{ display: block; }}
.backcover {{
  position: relative;
  width: 148mm;
  height: 210mm;
  overflow: hidden;
  background: {pal["field"]};
  color: {pal["ink"]};
  flex-shrink: 0;
}}
.backcover svg {{
  position: absolute;
  left: 0;
  top: 0;
  width: 148mm;
  height: 210mm;
  display: block;
}}
.backcover .colophon {{
  position: absolute;
  left: 16mm;
  top: 17mm;
  width: 20mm;
  text-align: center;
  font: 8pt/1.9 "Songti SC", "STSong", serif;
  letter-spacing: .1em;
}}
.backcover .colophon span {{ display: block; }}
</style>
</head>
<body>
{body_inner}
</body>
</html>
"""


def render_png(
    *,
    out_png: Path,
    title: str = "余地",
    date: str = "2026-10-13",
    seed: int = 2,
    palette_name: str = "芥末黄",
    motif: str = "fan",
    mast: str = "kai",
    series: str = "",
    spread: bool = False,
    keep_html: Path | None = None,
) -> Path:
    pal = palette_fn(seed, {"cover": {"palette": palette_name}})
    html = build_html(
        title=title,
        date=date,
        seed=seed,
        pal=pal,
        motif=motif,
        mast=mast,
        series=series,
        spread=spread,
    )
    out_png = out_png.resolve()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    win = "1118,794" if spread else "560,794"

    with tempfile.TemporaryDirectory() as td:
        html_path = keep_html.resolve() if keep_html else Path(td) / "cover.html"
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_text(html, encoding="utf-8")
        profile_dir = Path(td) / "chrome-profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            CHROME,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            f"--user-data-dir={profile_dir}",
            "--force-device-scale-factor=2",
            f"--window-size={win}",
            f"--screenshot={out_png}",
            html_path.as_uri(),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not out_png.exists():
            raise RuntimeError(f"Chrome screenshot failed ({res.returncode}): {res.stderr.strip()}")
    return out_png


def measure_metrics(png_path: Path, spread: bool = False) -> dict:
    """参照 zine/check.py 计算墨量、深色像素占比，以及摊开拼图的书脊像素一致率。"""
    try:
        from PIL import Image
    except ImportError:
        return {}
    im = Image.open(png_path).convert("RGB")
    W, H = im.size

    def cmyk(r: int, g: int, b: int) -> float:
        k = 1.0 - max(r, g, b) / 255.0
        if k >= 1.0:
            return 1.0
        c = (1.0 - r / 255.0 - k) / (1.0 - k)
        m = (1.0 - g / 255.0 - k) / (1.0 - k)
        y = (1.0 - b / 255.0 - k) / (1.0 - k)
        return (c + m + y + k) / 4.0

    # 对摊开图只测右半边（封面）的墨量，以及书脊左右 2mm 对称连续率
    cover_crop = im.crop((W // 2, 0, W, H)) if spread else im
    small = cover_crop.resize((cover_crop.width // 4, cover_crop.height // 4))
    data = list(small.get_flattened_data()) if hasattr(small, "get_flattened_data") else list(small.getdata())
    ink = sum(cmyk(*q) for q in data) / len(data)
    dark = sum(1 for q in data if 0.299 * q[0] + 0.587 * q[1] + 0.114 * q[2] < 64) / len(data)
    out = {"size": [W, H], "ink_pct": round(ink * 100, 1), "dark_pct": round(dark * 100, 1)}

    if spread:
        half = W // 2
        px_2mm = max(2, int(round(2.0 * half / 148.0)))
        pa = [im.getpixel((half + x, y)) for y in range(H) for x in range(px_2mm)]
        pb = [im.getpixel((half - 1 - x, y)) for y in range(H) for x in range(px_2mm)]
        same = sum(1 for u, v in zip(pa, pb) if max(abs(i - j) for i, j in zip(u, v)) < 24) / len(pa)
        out["spine_match_pct"] = round(same * 100, 1)
    return out


DEFAULT_BATCH = [
    # 原版基线：芥末黄 + fan + seed=2
    ("baseline_fan_s2.png", "fan", "芥末黄", 2, False),
    # branch：控制论树状分岔（2 个不同 seed）
    ("branch_green_s7.png", "branch", "灰绿", 7, False),
    ("branch_lavender_s19.png", "branch", "淡紫", 19, False),
    # flow：Tyler Hobbs 风格确定性流场（2 个不同 seed）
    ("flow_mustard_s3.png", "flow", "芥末黄", 3, False),
    ("flow_blush_s11.png", "flow", "淡粉", 11, False),
    # gridgap：Vera Molnár 微扰动网格 + 黄金余地（2 个不同 seed）
    ("gridgap_lavender_s5.png", "gridgap", "淡紫", 5, False),
    ("gridgap_green_s23.png", "gridgap", "灰绿", 23, False),
    # compound：1% 复利同心弧与临界跃迁（2 个不同 seed）
    ("compound_mustard_s9.png", "compound", "芥末黄", 9, False),
    ("compound_blush_s17.png", "compound", "淡粉", 17, False),
    # 封面 + 封底摊开拼图（展示跨书脊镜像无缝拼接）
    ("spread_flow_mustard_s3.png", "flow", "芥末黄", 3, True),
    ("spread_branch_green_s7.png", "branch", "灰绿", 7, True),
    ("spread_gridgap_lavender_s5.png", "gridgap", "淡紫", 5, True),
]


def main() -> None:
    ap = argparse.ArgumentParser(description="渲染拾页封面/封底高清 PNG")
    ap.add_argument("--title", default="余地")
    ap.add_argument("--date", default="2026-10-13")
    ap.add_argument("--motif", default="fan")
    ap.add_argument("--palette", default="芥末黄")
    ap.add_argument("--seed", type=int, default=2)
    ap.add_argument("--mast", default="kai", choices=["kai", "song", "hei"])
    ap.add_argument("--series", default="")
    ap.add_argument("--spread", action="store_true", help="渲染封底+封面摊开拼图 (296mm×210mm)")
    ap.add_argument("--out", type=Path, help="单个输出 PNG 路径")
    ap.add_argument("--batch-dir", type=Path, help="批量输出实验全部基线/新 motif/拼图到该目录")
    args = ap.parse_args()

    if args.batch_dir:
        args.batch_dir.mkdir(parents=True, exist_ok=True)
        for fname, motif, pal_name, seed, spread in DEFAULT_BATCH:
            out_path = render_png(
                out_png=args.batch_dir / fname,
                title=args.title,
                date=args.date,
                seed=seed,
                palette_name=pal_name,
                motif=motif,
                mast=args.mast,
                series=args.series,
                spread=spread,
            )
            m = measure_metrics(out_path, spread=spread)
            print(f"[OK] {fname:28s} motif={motif:8s} pal={pal_name:4s} seed={seed:2d} metrics={m}")
        return

    if not args.out:
        ap.error("请指定 --out 或 --batch-dir")

    out_path = render_png(
        out_png=args.out,
        title=args.title,
        date=args.date,
        seed=args.seed,
        palette_name=args.palette,
        motif=args.motif,
        mast=args.mast,
        series=args.series,
        spread=args.spread,
    )
    m = measure_metrics(out_path, spread=args.spread)
    print(f"[OK] {out_path} metrics={m}")


if __name__ == "__main__":
    main()
