# 样例书架

两期用公版文章排的样刊，用来看网页版，也用来试 `run.py web`。文章来自中文维基文库，繁体转简体，异体字归一；作者都在 1948 年或之前去世。它们比真实的一期薄。

```bash
export SHIYE_HOME=$PWD/examples/shelf          # 在仓库根目录
for d in 2026-11-30 2026-12-28; do
  python3 run.py prepare examples/shelf/issues/$d/书单.yaml --issue $d
  python3 run.py render $d
done
python3 run.py web && python3 -m http.server -d examples/shelf/web
```
