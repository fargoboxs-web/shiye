#!/usr/bin/env python3
"""独立封面/封底/跨页高清 PNG 预览脚本（适配新架构：封面.html / 封底.html / 封面.css + cover.json）。

复用 zine.cover_spread 与 zine.render.cn_date / PAPER，按与 zine/render.py 一致的 Jinja 上下文与
CSS 前置规则渲染封面与封底，套用 templates/issue.html 的封面/封底 CSS 数值，通过本机 Headless Chrome
输出 <prefix>_front.png、<prefix>_back.png、<prefix>_spread.png 及 <prefix>_meta.json。

用法：
  python3 scripts/cover_preview.py <issue_dir> <out_prefix> [--title 拾页] [--date 2026-10-13]
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from jinja2 import Environment, select_autoescape

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zine import cover_spread  # noqa: E402
from zine.render import PAPER, cn_date  # noqa: E402

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME_PROFILE = "/tmp/chrome-shiye-preview"


def _rgb_to_L(r: int, g: int, b: int) -> float:
    lin = [c / 255 / 12.92 if c / 255 <= 0.04045 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    y = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    return 116 * (y ** (1 / 3) if y > 0.008856 else 7.787 * y + 16 / 116) - 16


def _resolve_date(issue_dir: Path, cover: dict, sel: dict, cli_date: str | None) -> str:
    if cli_date:
        return cli_date
    if cover.get("date"):
        return str(cover["date"])
    d = (sel.get("issue") or {}).get("date")
    if d:
        return str(d)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", issue_dir.name):
        return issue_dir.name
    return "2026-10-13"


def _adapt_css_for_chrome(css: str) -> str:
    """浏览器屏幕渲染不应用 @page cover / @page back 的背景色，将其映射为 .cover / .backcover 规则。"""
    out = re.sub(r"@page\s+cover\s*\{", ".cover {", css)
    out = re.sub(r"@page\s+back\s*\{", ".backcover {", out)
    return out


def _extract_effective_field(cover_css: str, fallback: str) -> str:
    ms = list(re.finditer(r"(?:@page\s+cover|\.cover)\s*\{[^}]*background(?:-color)?:\s*(#[0-9A-Fa-f]{3,6})", cover_css))
    return ms[-1].group(1).upper() if ms else fallback


def _extract_effective_ink(cover_css: str, fallback: str) -> str:
    ms = list(re.finditer(r"\.cover(?:,\s*\.backcover)?\s*\{[^}]*(?<![-\w])color:\s*(#[0-9A-Fa-f]{3,6})", cover_css))
    return ms[-1].group(1).upper() if ms else fallback


def _build_html(
    *,
    view: str,
    title: str,
    y_cn: str,
    m_cn: str,
    paper: str,
    cover_html: str,
    back_html: str,
    cover_css: str,
) -> str:
    """生成 front / back / spread 独立 HTML，CSS 数值与 templates/issue.html 精确一致。"""
    front_inner = cover_html or (
        f'  <div class="mast"><div>{title[0]}</div><div>{title[1:]}</div></div>\n'
        f'  <div class="date"><span>{y_cn}</span><span>{m_cn}</span></div>'
    )
    back_inner = back_html or (
        f'  <div class="colophon"><span>{title}</span><span>{y_cn}</span><span>{m_cn}</span></div>'
    )
    cover_section = f'<section class="cover">{front_inner}</section>'
    back_section = f'<section class="backcover">{back_inner}</section>'

    if view == "spread":
        page_w = "296mm"
        body_inner = f'<main class="spread">\n{back_section}\n{cover_section}\n</main>'
    elif view == "back":
        page_w = "148mm"
        body_inner = back_section
    else:
        page_w = "148mm"
        body_inner = cover_section

    chrome_css = _adapt_css_for_chrome(cover_css)

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{title} {y_cn}{m_cn} ({view})</title>
<style>
@font-face {{ font-family: "KaiTi"; src: local("STKaiti"), local("Kaiti SC"), local("Kai"); }}
@font-face {{ font-family: "SongTi"; src: local("Songti SC"), local("STSong"); }}
@font-face {{ font-family: "HeiTi"; src: local("PingFang SC"), local("Hiragino Sans GB"); }}

* {{ box-sizing: border-box; }}
html, body {{
  margin: 0;
  padding: 0;
  width: {page_w};
  height: 210mm;
  overflow: hidden;
  background: {paper};
}}
.spread {{
  display: flex;
  width: 296mm;
  height: 210mm;
  background: {paper};
}}
/* ---------------- 封面：与 templates/issue.html 数值一致 ---------------- */
.cover {{
  position: relative;
  width: 148mm;
  height: 210mm;
  overflow: hidden;
  background: {paper};
  color: #1E1D1A;
  flex-shrink: 0;
}}
.cover svg {{ position: absolute; left: 0; top: 0; }}
.cover .mast {{ position: absolute; right: 16mm; top: 17mm; font: 400 58pt/1.08 "STKaiti", "Kai", serif; text-align: center; }}
.cover .series {{ position: absolute; right: 16mm; top: 66mm; width: 20mm; text-align: center; font: 500 7.5pt/1.6 "PingFang SC", "Hiragino Sans GB", sans-serif; letter-spacing: .25em; }}
.cover .date {{ position: absolute; right: 16mm; top: 78mm; width: 20mm; text-align: center; font: 8pt/1.9 "Songti SC", serif; letter-spacing: .1em; }}
.cover .date span {{ display: block; }}

/* ---------------- 封底：与 templates/issue.html 数值一致 ---------------- */
.backcover {{
  position: relative;
  width: 148mm;
  height: 210mm;
  overflow: hidden;
  background: {paper};
  color: #1E1D1A;
  flex-shrink: 0;
}}
.backcover svg {{ position: absolute; left: 0; top: 0; }}
.backcover .colophon {{ position: absolute; left: 16mm; top: 17mm; width: 20mm; text-align: center; font: 8pt/1.9 "Songti SC", serif; letter-spacing: .1em; }}
.backcover .colophon span {{ display: block; }}
.cover img.art, .backcover img.art {{ position: absolute; left: 0; top: 0; width: 148mm; height: 210mm; }}
{chrome_css}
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

    # 封面右上安全区：单页 x∈[104,140]mm, y∈[10,100]mm（296 坐标系 x∈[252,288], y∈[10,100]）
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
    sel_path = issue_dir / "selection.json"
    sel = json.loads(sel_path.read_text(encoding="utf-8")) if sel_path.exists() else {}
    sel_issue = dict(sel.get("issue") or {})

    title = (cli_title or cover.get("title") or sel_issue.get("name") or "拾页").strip()
    date = _resolve_date(issue_dir, cover, sel, cli_date)
    y_cn, m_cn = cn_date(date)

    # 按 run.py cmd_render 一致的方式合并 cover.json 字段进 issue
    for k in ("layers", "paper", "label_colors", "divider_edge"):
        if cover.get(k):
            sel_issue[k] = cover[k]
    sel_issue["date"] = date
    sel_issue["name"] = title

    paper = cover.get("paper") or sel_issue.get("paper") or PAPER
    cfg = {"name": title, "cover": cover}
    ctx: dict = {
        "issue": sel_issue,
        "cfg": cfg,
        "paper": paper,
        "cover": cover,
        "cn_date": (y_cn, m_cn),
    }

    art = cover.get("art")
    if art:
        info = cover_spread.image_pages(
            issue_dir / art["image"],
            issue_dir / ".cover-cache",
            focus=float(art.get("focus", 0.5)),
            focus_y=float(art.get("focus_y", 0.5)),
        )
        ctx["art"] = {
            "front": info["front"].resolve().as_uri(),
            "back": info["back"].resolve().as_uri(),
            "ppi": info["ppi"],
            "field": info["field"],
            "ink": art.get("ink") or "#1E1D1A",
        }
    else:
        ctx["art"] = None

    env = Environment(autoescape=select_autoescape(["html"]))
    for key, name in (("cover_html", "封面.html"), ("back_html", "封底.html"), ("cover_css", "封面.css")):
        f = issue_dir / name
        ctx[key] = env.from_string(f.read_text(encoding="utf-8")).render(**ctx) if f.exists() else ""

    # 与 zine/render.py 完全一致的 CSS 前置规则
    if ctx["cover_html"] and sel_issue.get("paper"):
        ctx["cover_css"] = "@page cover { background: %s; }\n@page back { background: %s; }\n" % ((sel_issue["paper"],) * 2) + ctx["cover_css"]
    if ctx["art"]:
        art_css = ""
        if not cover.get("paper") and not sel_issue.get("paper"):
            art_css += "@page cover { background: %s; }\n@page back { background: %s; }\n" % ((ctx["art"]["field"],) * 2)
        art_css += ".cover, .backcover { color: %s; }\n" % ctx["art"]["ink"]
        ctx["cover_css"] = art_css + ctx["cover_css"]

    mode = "image" if ctx["art"] else "program"
    field = _extract_effective_field(ctx["cover_css"], ctx["art"]["field"] if ctx["art"] else paper)
    ink = _extract_effective_ink(ctx["cover_css"], ctx["art"]["ink"] if ctx["art"] else "#1E1D1A")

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
                paper=paper,
                cover_html=ctx["cover_html"],
                back_html=ctx["back_html"],
                cover_css=ctx["cover_css"],
            )
            html_path = td_path / f"{view}.html"
            html_path.write_text(html, encoding="utf-8")
            _screenshot(html_path, out_png, win)

    metrics = _measure_front(front_png)
    meta: dict = {
        "issue_dir": str(issue_dir),
        "mode": mode,
        "title": title,
        "date": date,
        "cn_date": [y_cn, m_cn],
        "ppi": ctx["art"]["ppi"] if ctx["art"] else None,
        "field": field,
        "ink": ink,
        "safe_zone_L": metrics["safe_zone_L"],
        "outputs": {
            "front": str(front_png),
            "back": str(back_png),
            "spread": str(spread_png),
        },
        "metrics": metrics,
    }
    if ctx["art"]:
        meta["art"] = {
            "image": str(issue_dir / art["image"]),
            "focus": float(art.get("focus", 0.5)),
            "focus_y": float(art.get("focus_y", 0.5)),
        }

    meta_json.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ppi_str = f"{meta['ppi']}" if meta["ppi"] is not None else "-"
    print(
        f"[OK] {prefix_str} ({mode}) ppi={ppi_str} field={field} ink={ink} "
        f"safe_zone_L={metrics['safe_zone_L']} ink_pct={metrics['ink_pct']}% meta={meta_json}"
    )
    return meta


def main() -> None:
    ap = argparse.ArgumentParser(description="渲染拾页封面/封底/跨页高清 PNG 预览")
    ap.add_argument("issue_dir", type=Path, help="期目录路径（内含 cover.json、封面.html、封底.html、封面.css）")
    ap.add_argument("out_prefix", type=Path, help="输出路径前缀（生成 _front.png / _back.png / _spread.png / _meta.json）")
    ap.add_argument("--title", default=None, help="覆盖刊名（默认读 cover.json，缺省为「拾页」）")
    ap.add_argument("--date", default=None, help="覆盖日期（默认读 cover.json / selection.json，缺省为 2026-10-13）")
    args = ap.parse_args()
    render_issue_preview(args.issue_dir, args.out_prefix, cli_title=args.title, cli_date=args.date)


if __name__ == "__main__":
    main()
