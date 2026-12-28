"""把做好的每一期摆上网页版的书架：纸书的原页、适合手机读的正文、跨期的划线和想法（记忆库）。

纸书是主角，网页是它的副本：先 render 出 PDF，这里再从同一份 selection.json、译文、封面和 PDF 生成
  web/index.html                 书架、阅读、记忆库（templates/web.html）
  web/issues/<日期>/issue.json    这一期的目录和正文
  web/issues/<日期>/p001.webp …   纸书的每一页
正文的每一段都标了它在纸书的第几页，所以纸书和网页能互相跳。读者的划线不在这些文件里，见 rules/typesetting/web.md。
"""
from __future__ import annotations

import base64
import hashlib
import html
import io
import json
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import translate
from .parse import inline, normalize_zh
from .render import PAPER, ROOT, _lum, _piece_view, _walk, cn_date

READ_SPEED = 400                 # 汉字 / 分钟，只用来估「约几分钟」
PAGE_WIDTH = 1000                # 原页图的像素宽（A5 上约 170 ppi，手机放大一倍仍清楚）
_HAN = re.compile(r"[\u3400-\u9fff]")
_PROBE = 8                       # 用连续 8 个汉字去认它在哪一页


def _data_uri(path: Path, width: int = 1200) -> str:
    from PIL import Image
    with Image.open(path) as im:
        im = im.convert("RGB")
        if im.width > width:
            im = im.resize((width, round(im.height * width / im.width)))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=82)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def _han(s: str) -> str:
    return "".join(_HAN.findall(s))


def _plain(markup: str) -> str:
    """去掉标签，只剩正文的字。"""
    return re.sub(r"<[^>]+>", "", markup)


def _notes(blocks: list[dict], notes: list[dict]) -> None:
    """脚注挂在 term 第一次出现的地方，做成能点的注码；注文放在属性里，按在文中出现的先后编号。"""
    for n in notes or []:
        term = inline(n["term"])
        hb = next((b for b in _walk(blocks) if term in b["html"]), None)
        if hb:
            text = html.escape(normalize_zh(n["note"]), quote=True)
            hb["html"] = hb["html"].replace(term, f'{term}<button class="fn" data-note="{text}"></button>', 1)
    k = 0
    for hb in _walk(blocks):
        def number(m: re.Match) -> str:
            nonlocal k
            k += 1
            return f'{m.group(1)} aria-label="注 {k}" data-n="{k}">'
        hb["html"] = re.sub(r'(<button class="fn" data-note="[^"]*")>', number, hb["html"])


class _Pager:
    """顺着正文往后走，记下每一段落在纸书的第几页（印在页眉上的那个数）。"""

    def __init__(self, page_text: list[str], start: int):
        self.text, self.page = page_text, start

    def _find(self, probe: str) -> int | None:
        for p in range(self.page, min(self.page + 3, len(self.text) + 1)):
            if probe in self.text[p - 1]:
                return p
        return None

    def mark(self, markup: str) -> str:
        """返回 "23:0,24:132"：从第 0 个汉字起在 23 页，从第 132 个起在 24 页。"""
        s = _han(_plain(markup))
        out: list[tuple[int, int]] = []
        for i in range(0, max(1, len(s) - _PROBE + 1), 4):
            p = self._find(s[i:i + _PROBE]) if s else None
            if p and (not out or p != out[-1][0]):
                out.append((p, i if out else 0))
                self.page = p
        return ",".join(f"{p}:{i}" for p, i in out or [(self.page, 0)])


def _block(b: dict, pager: _Pager) -> str:
    """_piece_view 给的一个块 → 网页里的一段。"""
    t = b["type"]
    if t == "h":
        tag = "h4" if b.get("sub") else "h3"
        return f'<{tag}>{b["html"]}</{tag}>'
    if t == "img":
        cap = f'<figcaption>{b["caption"]}</figcaption>' if b.get("caption") else ""
        return f'<figure><img src="{_data_uri(Path(unquote(urlparse(b["src"]).path)))}" alt="">{cap}</figure>'
    if t == "list":
        return '<ul class="list">' + "".join(
            f'<li class="t{" num" if i.get("num") else ""}" data-pg="{pager.mark(i["html"])}">{i["html"]}</li>' for i in b["items"]) + "</ul>"
    if t == "box":
        head = f'<p class="boxtitle">{b["title"]}</p>' if b.get("title") else ""
        return f'<aside class="box">{head}' + "".join(_block({**i, "type": "p"} if i["type"] == "li" else i, pager) for i in b["items"]) + "</aside>"
    cls = {"quote": "t quote", "verse": "t verse", "epi": "t epi", "epi-by": "t epi-by"}.get(t, "t")
    return f'<p class="{cls}" data-pg="{pager.mark(b["html"])}">{b["html"]}</p>'


def _pages(pdf: Path, out: Path) -> tuple[list[str], dict[int, int]]:
    """PDF 每页存成图；返回每页的汉字，和每篇篇首页的页码。"""
    import pdfplumber
    texts = []
    with pdfplumber.open(pdf) as doc:
        for i, page in enumerate(doc.pages, 1):
            im = page.to_image(resolution=PAGE_WIDTH / (float(page.width) / 72)).original.convert("RGB")
            im.save(out / f"p{i:03d}.webp", "WEBP", quality=78, method=4)
            texts.append(_han(page.extract_text() or ""))
    return texts, _anchors(pdf)


def _anchors(pdf: Path) -> dict[int, int]:
    """篇首页在 PDF 里有 piece-N 锚点。"""
    from pypdf import PdfReader
    r = PdfReader(pdf)
    return {int(k.split("-")[1]): r.get_destination_page_number(d) + 1
            for k, d in r.named_destinations.items() if re.fullmatch(r"piece-\d+", k)}


def build_issue(selection: dict, books: dict[str, dict], cover: dict, issue_dir: Path, pdf: Path, out: Path) -> dict:
    """一期 → out/issues/<日期>/；返回书架要用的那一条。"""
    date = str(selection["issue"]["date"])
    dest = out / "issues" / date
    dest.mkdir(parents=True, exist_ok=True)      # 只覆盖不清空；页数以 issue.json 为准，多出来的旧页图不会被用到
    texts, starts = _pages(pdf, dest)
    layers = cover.get("layers") or [cover.get("paper") or PAPER]
    pieces = []
    for k, p in enumerate(selection["pieces"]):
        book = books[p["book"]]
        v = _piece_view({**p, "notes": []}, book, translate.load(issue_dir, p, book), issue_dir)
        _notes(v["blocks"], p.get("notes"))
        color, first = layers[k % len(layers)], starts.get(k + 1, 1)
        pager = _Pager(texts, first + 1)          # 篇首页的下一页起是正文
        pieces.append({
            # 划线记在这个 id 上：重排、换顺序都不变
            "id": hashlib.md5(f'{p["book"]}#{p["chapter"]}'.encode()).hexdigest()[:8],
            "title": v["chapter_title"], "book": v["book_title"], "author": v["author"], "year": v["year"],
            "translator": v["translator"], "label": v["chapter_label"], "lead": v["context_html"], "intro": v["intro_html"],
            "color": color, "dark": _lum(color) < 0.47, "page": first, "chars": v["chars"],
            "minutes": max(1, round(v["chars"] / READ_SPEED)),
            "html": "\n".join(_block(b, pager) for b in v["blocks"])})
    head = {"date": date, "name": cover.get("title") or "拾页", "cn": "".join(cn_date(date)),
            "paper": cover.get("paper") or PAPER, "pages": len(texts)}
    (dest / "issue.json").write_text(json.dumps({**head, "pieces": pieces}, ensure_ascii=False), encoding="utf-8")
    return {**head, "pieces": [{x: q[x] for x in ("id", "title", "book", "author", "color", "dark", "page", "chars", "minutes")} for q in pieces]}


def write_shelf(shelf: list[dict], out: Path) -> Path:
    """书架按日期倒序写进 index.html；JSON 里的 < 转义，免得提前结束 <script>。"""
    data = json.dumps(sorted(shelf, key=lambda s: s["date"], reverse=True), ensure_ascii=False).replace("<", "\\u003c")
    f = out / "index.html"
    f.write_text((ROOT / "templates" / "web.html").read_text(encoding="utf-8").replace("/*SHELF*/[]", data), encoding="utf-8")
    return f
