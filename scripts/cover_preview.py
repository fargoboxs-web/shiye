#!/usr/bin/env python3
"""独立封面/封底/跨页高清 PNG 预览脚本（支持 program 与 image 双模式）。

完全复用 templates/issue.html 的封面/封底 CSS 数值，直接调用 zine/render.py 的
cover_pages、cover_image_pages、palette、cn_date，通过本机 Headless Chrome
输出 <prefix>_front.png、<prefix>_back.png、<prefix>_spread.png 及 <prefix>_meta.json。

用法：
  python3 scripts/cover_preview.py <issue_dir> <out_prefix> [--title 余地] [--date 2026-10-13]
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zine.render import INK, cn_date, cover_image_pages, cover_pages, palette  # noqa: E402

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME_PROFILE = "/tmp/chrome-shiye-preview"

MAST_CSS_FONTS = {
    "kai": '"STKaiti", "Kai", serif',
    "song": '"Songti SC", serif',
    "hei": '"PingFang SC", "Hiragino Sans GB", sans-serif',
}


def _rgb_to_L(r: int, g: int, b: int) -> float:
    lin = [c / 255 / 12.92 if c / 255 <= 0.04045 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    y = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    return 116 * (y ** (1 / 3) if y > 0.008856 else 7.787 * y + 16 / 116) - 16


def _resolve_date(issue_dir: Path, cover: dict, cli_date: str | None) -> str:
    if cli_date:
        return cli_date
    if cover.get("date"):
        return str(cover["date"])
    sel_path = issue_dir / "selection.json"
    if sel_path.exists():
        try:
            d = json.loads(sel_path.read_text(encoding="utf-8")).get("issue", {}).get("date")
            if d:
                return str(d)
        except Exception:
            pass
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", issue_dir.name):
        return issue_dir.name
    return "2026-10-13"


def _build_html(
    *,
    view: str,
    title: str,
    y_cn: str,
    m_cn: str,
    pal: dict,
    cover_art_html: str,
    back_art_html: str,
    mast: str = "kai",
    series: str = "",
) -> str:
    """生成 front / back / spread 独立 HTML，CSS 数值与 templates/issue.html 精确一致。"""
    mast_family = MAST_CSS_FONTS.get(mast, MAST_CSS_FONTS["kai"])
    series_html = f'<div class="series">{series}</div>' if series else ""
    cover_section = (
        f'<section class="cover">{cover_art_html}\n'
        f'  <div class="mast"><div>{title[0]}</div><div>{title[1:]}</div></div>\n'
        f'  {series_html}\n'
        f'  <div class="date"><span>{y_cn}</span><span>{m_cn}</span></div>\n'
        f'</section>'
    )
    back_section = (
        f'<section class="backcover">{back_art_html}\n'
        f'  <div class="colophon"><span>{title}</span><span>{y_cn}</span><span>{m_cn}</span></div>\n'
        f'</section>'
    )

    if view == "spread":
        page_w = "296mm"
        body_inner = f'<main class="spread">\n{back_section}\n{cover_section}\n</main>'
    elif view == "back":
        page_w = "148mm"
        body_inner = back_section
    else:
        page_w = "148mm"
        body_inner = cover_section

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{title} {y_cn}{m_cn} ({view})</title>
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
/* ---------------- 封面：与 templates/issue.html 数值一致 ---------------- */
.cover {{
  position: relative;
  width: 148mm;
  height: 210mm;
  overflow: hidden;
  background: {pal["field"]};
  color: {pal["ink"]};
  flex-shrink: 0;
}}
.cover svg {{ position: absolute; left: 0; top: 0; }}
.cover img.art, .backcover img.art {{ position: absolute; left: 0; top: 0; width: 148mm; height: 210mm; }}
.cover .mast {{ position: absolute; right: 16mm; top: 17mm; font: 400 58pt/1.08 {mast_family}; text-align: center; }}
.cover .series {{ position: absolute; right: 16mm; top: 66mm; width: 20mm; text-align: center; font: 500 7.5pt/1.6 "PingFang SC", "Hiragino Sans GB", sans-serif; letter-spacing: .25em; }}
.cover .date {{ position: absolute; right: 16mm; top: 78mm; width: 20mm; text-align: center; font: 8pt/1.9 "Songti SC", serif; letter-spacing: .1em; }}
.cover .date span {{ display: block; }}

/* ---------------- 封底：跨页图的左半 ---------------- */
.backcover {{
  position: relative;
  width: 148mm;
  height: 210mm;
  overflow: hidden;
  background: {pal["field"]};
  color: {pal["ink"]};
  flex-shrink: 0;
}}
.backcover svg {{ position: absolute; left: 0; top: 0; }}
.backcover .colophon {{ position: absolute; left: 16mm; top: 17mm; width: 20mm; text-align: center; font: 8pt/1.9 "Songti SC", serif; letter-spacing: .1em; }}
.backcover .colophon span {{ display: block; }}
</style>
</head>
<body>
{body_inner}
</body>
</html>
"""


def _screenshot(html_path: Path, out_png: Path, window_size: str) -> None:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        CHROME,
        "--headless=new",
        "--disable-gpu",
        "--hide-scrollbars",
        f"--user-data-dir={CHROME_PROFILE}",
        "--force-device-scale-factor=2",
        f"--window-size={window_size}",
        f"--screenshot={out_png}",
        html_path.resolve().as_uri(),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not out_png.exists():
        raise RuntimeError(f"Chrome screenshot failed ({res.returncode}): {res.stderr.strip()}")


def _measure_front(front_png: Path) -> dict:
    from PIL import Image

    im = Image.open(front_png).convert("RGB")
    W, H = im.size

    def cmyk(r: int, g: int, b: int) -> float:
        k = 1.0 - max(r, g, b) / 255.0
        if k >= 1.0:
            return 1.0
        c = (1.0 - r / 255.0 - k) / (1.0 - k)
        m = (1.0 - g / 255.0 - k) / (1.0 - k)
        y = (1.0 - b / 255.0 - k) / (1.0 - k)
        return (c + m + y + k) / 4.0

    small = im.resize((max(1, W // 4), max(1, H // 4)))
    data = list(small.get_flattened_data()) if hasattr(small, "get_flattened_data") else list(small.getdata())
    ink = sum(cmyk(*q) for q in data) / len(data)
    dark = sum(1 for q in data if 0.299 * q[0] + 0.587 * q[1] + 0.114 * q[2] < 64) / len(data)

    # 封面右上安全区：单页 x∈[104,140], y∈[10,100]（296 坐标系 x∈[252,288], y∈[10,100]）
    sx0 = max(0, int(round(104.0 / 148.0 * W)))
    sx1 = min(W, int(round(140.0 / 148.0 * W)))
    sy0 = max(0, int(round(10.0 / 210.0 * H)))
    sy1 = min(H, int(round(100.0 / 210.0 * H)))
    safe = im.crop((sx0, sy0, sx1, sy1)).resize((max(1, (sx1 - sx0) // 4), max(1, (sy1 - sy0) // 4)))
    spx = list(safe.get_flattened_data()) if hasattr(safe, "get_flattened_data") else list(safe.getdata())
    safe_L = sum(_rgb_to_L(*q) for q in spx) / len(spx) if spx else 100.0

    return {
        "front_px": [W, H],
        "ink_pct": round(ink * 100, 1),
        "dark_pct": round(dark * 100, 1),
        "safe_zone_L": round(safe_L, 1),
    }


def render_issue_preview(
    issue_dir: Path,
    out_prefix: Path,
    *,
    cli_title: str | None = None,
    cli_date: str | None = None,
) -> dict:
    issue_dir = Path(issue_dir).resolve()
    cover_path = issue_dir / "cover.json"
    cover = json.loads(cover_path.read_text(encoding="utf-8")) if cover_path.exists() else {}

    title = (cli_title or cover.get("title") or "余地").strip()
    date = _resolve_date(issue_dir, cover, cli_date)
    y_cn, m_cn = cn_date(date)
    mode = cover.get("mode") or "program"
    mast = cover.get("mast") or "kai"
    series = cover.get("series") or ""

    meta: dict = {
        "issue_dir": str(issue_dir),
        "mode": mode,
        "title": title,
        "date": date,
        "cn_date": [y_cn, m_cn],
    }

    if mode == "image":
        from PIL import Image

        img_rel = cover.get("image")
        if not img_rel:
            raise ValueError(f"{cover_path} 中 mode='image' 缺少 image 字段")
        img_src = Path(img_rel)
        if not img_src.is_absolute():
            img_src = issue_dir / img_src
        focus = float(cover.get("focus", 0.5))
        focus_y = float(cover.get("focus_y", 0.5))
        sliced = cover_image_pages(img_src, issue_dir / ".cover-cache", focus=focus, focus_y=focus_y)
        front_w, front_h = Image.open(sliced["front"]).size
        pal = {
            "name": "image",
            "field": sliced["field"],
            "ink": cover.get("ink") or INK,
        }
        cover_art_html = f'<img class="art" src="{sliced["front"].resolve().as_uri()}" alt="">'
        back_art_html = f'<img class="art" src="{sliced["back"].resolve().as_uri()}" alt="">'
        meta.update({
            "image": str(img_src),
            "focus": focus,
            "focus_y": focus_y,
            "ppi": sliced["ppi"],
            "field": sliced["field"],
            "ink": pal["ink"],
            "crop_half_px": [front_w, front_h],
            "crop_spread_px": [front_w * 2, front_h],
            "front_slice": str(sliced["front"]),
            "back_slice": str(sliced["back"]),
        })
        print(
            f"[IMAGE] src={img_src.name} crop_half={front_w}x{front_h}px "
            f"(spread={front_w * 2}x{front_h}px) ppi={sliced['ppi']} field={sliced['field']} ink={pal['ink']}"
        )
    else:
        seed = int(cover.get("seed") if cover.get("seed") is not None else (int(re.sub(r"\D", "", date) or 1) % 9973))
        pal = dict(palette(seed, {"cover": cover}))
        if cover.get("ink"):
            pal["ink"] = cover["ink"]
        motif = cover.get("motif") or "fan"
        cover_art_html, back_art_html = cover_pages(
            seed, pal, motif=motif, svg=cover.get("svg"), spread_svg=cover.get("spread_svg")
        )
        meta.update({
            "motif": motif,
            "seed": seed,
            "palette": pal["name"],
            "field": pal["field"],
            "ink": pal["ink"],
        })

    prefix_str = str(Path(out_prefix).resolve())
    front_png = Path(f"{prefix_str}_front.png")
    back_png = Path(f"{prefix_str}_back.png")
    spread_png = Path(f"{prefix_str}_spread.png")
    meta_json = Path(f"{prefix_str}_meta.json")

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        for view, out_png, win in (
            ("front", front_png, "560,794"),
            ("back", back_png, "560,794"),
            ("spread", spread_png, "1118,794"),
        ):
            html = _build_html(
                view=view,
                title=title,
                y_cn=y_cn,
                m_cn=m_cn,
                pal=pal,
                cover_art_html=cover_art_html,
                back_art_html=back_art_html,
                mast=mast,
                series=series,
            )
            html_path = td_path / f"{view}.html"
            html_path.write_text(html, encoding="utf-8")
            _screenshot(html_path, out_png, win)

    metrics = _measure_front(front_png)
    meta["outputs"] = {
        "front": str(front_png),
        "back": str(back_png),
        "spread": str(spread_png),
    }
    meta["metrics"] = metrics
    meta_json.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[OK] {prefix_str} ({mode}) metrics={metrics} meta={meta_json}")
    return meta


def main() -> None:
    ap = argparse.ArgumentParser(description="渲染拾页封面/封底/跨页高清 PNG 预览")
    ap.add_argument("issue_dir", type=Path, help="期目录路径（内含 cover.json，image 模式还含图片文件）")
    ap.add_argument("out_prefix", type=Path, help="输出路径前缀（生成 _front.png / _back.png / _spread.png / _meta.json）")
    ap.add_argument("--title", default=None, help="覆盖刊名（默认读 cover.json，缺省为「余地」）")
    ap.add_argument("--date", default=None, help="覆盖日期（默认读 cover.json / selection.json，缺省为 2026-10-13）")
    args = ap.parse_args()
    render_issue_preview(args.issue_dir, args.out_prefix, cli_title=args.title, cli_date=args.date)


if __name__ == "__main__":
    main()
