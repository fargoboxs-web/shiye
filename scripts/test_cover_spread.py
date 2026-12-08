#!/usr/bin/env python3
"""拾页新架构跨页封面自测脚本：
1. flow / gridgap / branch × seed 1–20：确定性、无 opacity/gradient/filter、仅使用传入 colors、
   满足双安全区与书脊带关键小物件约束、非镜像；非法 motif 抛 ValueError；
2. split_svg：输出 viewBox="148 0 148 210" 与 viewBox="0 0 148 210"，兼容外层带 <svg> 根标签输入；
3. image_pages：对 PIL 生成的 3:2 测试图切出 148:210（误差 ±1px）左右两半、合理 ppi 与 field，改 focus 重切；
4. run.py cover-spread：临时期目录下测试 --motif / --svg / --image、Jinja 标记、--force 防覆盖、cover.json 读写；
5. import zine.render 成功（无 weasyprint 报错）；cover.schema.json 包含合法 art 定义；
6. py_compile 检查全部 6 个核心脚本通过。
"""
from __future__ import annotations

import json
import py_compile
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from zine import cover_spread  # noqa: E402

MOTIFS = ("flow", "gridgap", "branch")


def _parse_svg(svg_str: str) -> ET.Element:
    return ET.fromstring(svg_str)


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1]


def _extract_points(el: ET.Element) -> list[tuple[float, float]]:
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


def test_1_generate_motifs() -> None:
    try:
        cover_spread.generate("invalid_motif", 1)
        raise AssertionError("非法 motif 未抛出 ValueError")
    except ValueError:
        pass

    color_sets = [
        None,
        ["#1F3D2B", "#F6F1E6", "#C84B31"],
    ]
    for custom in color_sets:
        expected_colors = cover_spread.DEFAULT_COLORS if custom is None else custom
        allowed = {c.upper() for c in expected_colors}
        accent = expected_colors[2].upper()

        for motif in MOTIFS:
            for seed in range(1, 21):
                b1 = cover_spread.generate(motif, seed, colors=custom)
                b2 = cover_spread.generate(motif, seed, colors=custom)
                assert b1 == b2, f"非确定性：{motif} seed={seed}"

                low = b1.lower()
                assert 'opacity="0.' not in low and "opacity=" not in low, f"{motif} seed={seed} 含 opacity"
                assert "gradient" not in low, f"{motif} seed={seed} 含 gradient"
                assert "filter" not in low, f"{motif} seed={seed} 含 filter"

                used = {c.upper() for c in re.findall(r"#[0-9A-Fa-f]{6}", b1)}
                assert used <= allowed, f"{motif} seed={seed} 使用了传入 colors 之外的颜色：{used - allowed}"
                assert accent in used, f"{motif} seed={seed} 缺少强调色 {accent}"

                root = _parse_svg(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 296 210">{b1}</svg>')
                left_pts: list[tuple[float, float]] = []
                right_pts: list[tuple[float, float]] = []
                for el in root:
                    tag = _strip_ns(el.tag)
                    fill = (el.attrib.get("fill") or "").upper()
                    stroke = (el.attrib.get("stroke") or "").upper()
                    pts = _extract_points(el)

                    for x, y in pts:
                        assert not (252.0 <= x <= 288.0 and 10.0 <= y <= 100.0), (
                            f"{motif} seed={seed} 侵入封面安全区：({x:.1f}, {y:.1f})"
                        )
                        assert not (8.0 <= x <= 44.0 and 10.0 <= y <= 48.0), (
                            f"{motif} seed={seed} 侵入封底安全区：({x:.1f}, {y:.1f})"
                        )
                        if x < 148.0:
                            left_pts.append((round(x, 1), round(y, 1)))
                        elif x > 148.0:
                            right_pts.append((round(x, 1), round(y, 1)))

                    if tag == "circle":
                        cx = float(el.attrib["cx"])
                        assert not (140.0 <= cx <= 156.0), f"{motif} seed={seed} 圆点落在书脊带 cx={cx}"
                    if tag == "rect" and fill == accent:
                        rx = float(el.attrib["x"])
                        rw = float(el.attrib["width"])
                        assert not (rx + rw >= 140.0 and rx <= 156.0), f"{motif} seed={seed} 强调方格落在书脊带 x={rx}"
                    if tag == "path" and stroke == accent and pts:
                        ex, _ = pts[-1]
                        assert not (140.0 <= ex <= 156.0), f"{motif} seed={seed} 强调线端点落在书脊带 ex={ex}"
                        assert ex > 156.0, f"{motif} seed={seed} 强调线端点未进入封面页 ex={ex}"

                mirrored_right = {(round(296.0 - x, 1), y) for x, y in right_pts}
                left_set = set(left_pts)
                assert left_set and mirrored_right, f"{motif} seed={seed} 某一页为空"
                overlap = len(left_set & mirrored_right) / max(1, len(left_set | mirrored_right))
                assert overlap < 0.25, f"{motif} seed={seed} 左右两页疑似镜像（重合率 {overlap:.2%}）"

    print("[PASS] 1. flow/gridgap/branch × seed 1–20 确定性、配色纯净、无透明渐变滤镜、双安全区与书脊带合规")


def test_2_split_svg() -> None:
    frag = '<circle cx="80" cy="120" r="10" fill="#1E1D1A"/><rect x="180" y="120" width="20" height="20" fill="#D94F2B"/>'
    front, back = cover_spread.split_svg(frag)
    assert 'viewBox="148 0 148 210"' in front and 'width="148mm" height="210mm"' in front
    assert 'viewBox="0 0 148 210"' in back and 'width="148mm" height="210mm"' in back
    f_root, b_root = _parse_svg(front), _parse_svg(back)
    assert f_root.attrib["viewBox"] == "148 0 148 210"
    assert b_root.attrib["viewBox"] == "0 0 148 210"
    assert len(list(f_root)) == 2 and len(list(b_root)) == 2

    # 外层包了 <?xml ...?> 和 <svg ...> 根标签时应自动剥离，不产生嵌套 <svg>
    wrapped = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 296 210" width="296mm" height="210mm">\n'
        f'  {frag}\n'
        "</svg>\n"
    )
    wf, wb = cover_spread.split_svg(wrapped)
    wf_root, wb_root = _parse_svg(wf), _parse_svg(wb)
    assert wf_root.attrib["viewBox"] == "148 0 148 210"
    assert wb_root.attrib["viewBox"] == "0 0 148 210"
    assert all(_strip_ns(el.tag) != "svg" for el in wf_root), "外层 <svg> 未剥离导致嵌套"
    assert len(list(wf_root)) == 2 and len(list(wb_root)) == 2
    assert wf == front and wb == back

    print("[PASS] 2. split_svg 正确拆分双 viewBox 并自动剥离外层 <svg> 根标签")


def test_3_image_pages() -> None:
    from PIL import Image, ImageDraw

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        w, h = 3000, 2000
        im = Image.new("RGB", (w, h), (239, 233, 220))  # #EFE9DC
        draw = ImageDraw.Draw(im)
        for gx in range(180, w - 180, 120):
            draw.line([(gx, 140), (gx, h - 140)], fill=(40, 40, 40), width=4)
        for gy in range(140, h - 140, 120):
            draw.line([(180, gy), (w - 180, gy)], fill=(40, 40, 40), width=4)
        draw.rectangle([220, 900, 340, 1100], fill=(217, 79, 43))
        draw.rectangle([w - 340, 900, w - 220, 1100], fill=(31, 61, 43))

        src = td_path / "cover-art.png"
        im.save(src)
        cache_dir = td_path / ".cover-cache"

        res = cover_spread.image_pages(src, cache_dir, focus=0.5, focus_y=0.5)
        assert res["front"].exists() and res["back"].exists()
        assert res["front"] != res["back"]

        fw, fh = Image.open(res["front"]).size
        bw, bh = Image.open(res["back"]).size
        assert (fw, fh) == (bw, bh), f"左右两半尺寸不一致：{(fw, fh)} vs {(bw, bh)}"
        expected_w = fh * (148.0 / 210.0)
        assert abs(fw - expected_w) <= 1.0, f"单页宽高比偏离 148:210：{fw}×{fh}（期望宽 {expected_w:.2f}）"

        expected_ppi = min(fw / (148.0 / 25.4), fh / (210.0 / 25.4))
        assert abs(res["ppi"] - round(expected_ppi, 1)) <= 0.2
        assert 235.0 <= res["ppi"] <= 250.0, f"ppi 异常：{res['ppi']}"
        assert res["field"] == "#EFE9DC", f"field 异常：{res['field']}"

        # 同参数命中缓存
        res_same = cover_spread.image_pages(src, cache_dir, focus=0.5, focus_y=0.5)
        assert res_same["front"] == res["front"] and res_same["back"] == res["back"]

        # 改 focus 必须重切、不命中旧缓存，且内容有区别
        res_l = cover_spread.image_pages(src, cache_dir, focus=0.0, focus_y=0.5)
        res_r = cover_spread.image_pages(src, cache_dir, focus=1.0, focus_y=0.5)
        assert res_l["front"] != res["front"] and res_r["front"] != res_l["front"]
        assert Image.open(res_l["back"]).tobytes() != Image.open(res_r["back"]).tobytes()

    print(f"[PASS] 3. image_pages 3:2 切半 ({fw}×{fh}px, ppi={res['ppi']}, field={res['field']}) 与 focus 重切正常")


def _run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(ROOT / "run.py"), *args],
        capture_output=True,
        text=True,
    )


def _assert_jinja_markers(front_text: str, back_text: str) -> None:
    assert 'class="mast"' in front_text and "{{ cfg.name[0] }}" in front_text and "{{ cfg.name[1:] }}" in front_text
    assert 'class="date"' in front_text and "{{ cn_date[0] }}" in front_text and "{{ cn_date[1] }}" in front_text
    assert 'class="colophon"' in back_text and "{{ cfg.name }}" in back_text
    assert "{{ cn_date[0] }}" in back_text and "{{ cn_date[1] }}" in back_text


def test_4_cli_cover_spread() -> None:
    from PIL import Image

    with tempfile.TemporaryDirectory() as td:
        base = Path(td)

        # (a) --motif 模式 + 防覆盖 + --force
        d_motif = base / "2026-11-01"
        d_motif.mkdir()
        r = _run_cli(
            "cover-spread", str(d_motif),
            "--motif", "flow", "--seed", "7",
            "--colors", "#1E1D1A,#FBF8F1,#D94F2B",
            "--paper", "#E6B93F", "--ink", "#1E1D1A",
        )
        assert r.returncode == 0, f"--motif 失败：{r.stderr}"
        f1 = (d_motif / "封面.html").read_text(encoding="utf-8")
        b1 = (d_motif / "封底.html").read_text(encoding="utf-8")
        css1 = (d_motif / "封面.css").read_text(encoding="utf-8")
        _assert_jinja_markers(f1, b1)
        assert 'viewBox="148 0 148 210"' in f1 and 'viewBox="0 0 148 210"' in b1
        assert "@page cover { background: #E6B93F; }" in css1
        assert "@page back { background: #E6B93F; }" in css1
        assert ".cover, .backcover { color: #1E1D1A; }" in css1

        # 无 --force 时应报错且不覆盖原内容
        r_dup = _run_cli("cover-spread", str(d_motif), "--motif", "branch", "--seed", "2")
        assert r_dup.returncode != 0, "已有 封面.html 时未加 --force 竟然成功"
        assert (d_motif / "封面.html").read_text(encoding="utf-8") == f1, "未加 --force 却覆盖了 封面.html"

        # 加 --force 后允许覆盖
        r_force = _run_cli("cover-spread", str(d_motif), "--motif", "branch", "--seed", "2", "--force")
        assert r_force.returncode == 0, f"--force 失败：{r_force.stderr}"
        f2 = (d_motif / "封面.html").read_text(encoding="utf-8")
        b2 = (d_motif / "封底.html").read_text(encoding="utf-8")
        _assert_jinja_markers(f2, b2)
        assert f2 != f1

        # (b) --svg 模式（带外层 <svg> 的文件）
        d_svg = base / "2026-11-02"
        d_svg.mkdir()
        svg_file = d_svg / "spread.svg"
        svg_file.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 296 210">'
            '<circle cx="70" cy="140" r="18" fill="#1E1D1A"/>'
            '<circle cx="210" cy="140" r="18" fill="#D94F2B"/>'
            "</svg>\n",
            encoding="utf-8",
        )
        r_svg = _run_cli("cover-spread", str(d_svg), "--svg", str(svg_file))
        assert r_svg.returncode == 0, f"--svg 失败：{r_svg.stderr}"
        fs = (d_svg / "封面.html").read_text(encoding="utf-8")
        bs = (d_svg / "封底.html").read_text(encoding="utf-8")
        _assert_jinja_markers(fs, bs)
        assert 'viewBox="148 0 148 210"' in fs and 'viewBox="0 0 148 210"' in bs
        assert fs.count("<svg") == 1 and bs.count("<svg") == 1
        assert (d_svg / "封面.css").exists() and (d_svg / "封面.css").read_text(encoding="utf-8") == ""

        # (c) --image 模式：无 cover.json 时报错；有 cover.json 时写入 art 并保留原有字段
        d_img = base / "2026-11-03"
        d_img.mkdir()
        Image.new("RGB", (2400, 1600), (242, 236, 224)).save(d_img / "cover-art.jpg")

        r_no_json = _run_cli("cover-spread", str(d_img), "--image", "cover-art.jpg")
        assert r_no_json.returncode != 0, "缺少 cover.json 时 --image 应该报错"
        assert not (d_img / "封面.html").exists(), "报错时不应写出 封面.html"

        orig_cover = {
            "title": "余地",
            "candidates": ["余地", "留白"],
            "layers": ["#D9D4E7", "#E6B93F", "#DCE5DF", "#F0D9D0", "#C8D5C2"],
        }
        (d_img / "cover.json").write_text(json.dumps(orig_cover, ensure_ascii=False, indent=2), encoding="utf-8")

        r_img = _run_cli(
            "cover-spread", str(d_img),
            "--image", "cover-art.jpg",
            "--focus", "0.4", "--focus-y", "0.6", "--ink", "#22302D",
        )
        assert r_img.returncode == 0, f"--image 失败：{r_img.stderr}"
        fi = (d_img / "封面.html").read_text(encoding="utf-8")
        bi = (d_img / "封底.html").read_text(encoding="utf-8")
        _assert_jinja_markers(fi, bi)
        assert '<img class="art" src="{{ art.front }}" alt="">' in fi
        assert '<img class="art" src="{{ art.back }}" alt="">' in bi

        saved = json.loads((d_img / "cover.json").read_text(encoding="utf-8"))
        assert saved["title"] == "余地"
        assert saved["candidates"] == ["余地", "留白"]
        assert saved["layers"] == orig_cover["layers"]
        assert saved["art"] == {"image": "cover-art.jpg", "focus": 0.4, "focus_y": 0.6, "ink": "#22302D"}

    print("[PASS] 4. run.py cover-spread 的 --motif / --svg / --image、防覆盖与 cover.json 写入正常")


def test_5_render_import_and_schema() -> None:
    import zine.render as render_mod

    assert callable(render_mod.render)
    assert render_mod.cn_date("2026-10-13") == ("二〇二六年", "十月")

    schema_path = ROOT / "interfaces" / "schemas" / "cover.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    art_schema = schema["properties"]["art"]
    assert art_schema["type"] == "object"
    assert art_schema["required"] == ["image"]
    props = art_schema["properties"]
    assert props["image"]["type"] == "string"
    assert props["focus"]["type"] == "number" and props["focus"]["minimum"] == 0 and props["focus"]["maximum"] == 1 and props["focus"]["default"] == 0.5
    assert props["focus_y"]["type"] == "number" and props["focus_y"]["minimum"] == 0 and props["focus_y"]["maximum"] == 1 and props["focus_y"]["default"] == 0.5
    assert props["ink"]["type"] == "string"

    print("[PASS] 5. import zine.render 成功（无 weasyprint 依赖报错）；cover.schema.json 的 art 定义合法")


def test_6_py_compile() -> None:
    files = [
        ROOT / "run.py",
        ROOT / "zine" / "render.py",
        ROOT / "zine" / "check.py",
        ROOT / "zine" / "cover_spread.py",
        ROOT / "scripts" / "cover_preview.py",
        ROOT / "scripts" / "test_cover_spread.py",
    ]
    for f in files:
        py_compile.compile(str(f), doraise=True)
    print(f"[PASS] 6. py_compile 全部 {len(files)} 个脚本编译通过")


def main() -> None:
    test_1_generate_motifs()
    test_2_split_svg()
    test_3_image_pages()
    test_4_cli_cover_spread()
    test_5_render_import_and_schema()
    test_6_py_compile()
    print("ALL TESTS PASSED")


if __name__ == "__main__":
    main()
