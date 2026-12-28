# 做书台

手机上用的 app（`app/`）和它的后端（`server/`）。前后端分开：页面只认 `app/api.js` 里的几个接口，后端只出 JSON、页图和 PDF。

选书、选篇、导语、刊名、封面都由 agent 做。后端启动 Claude Code，让它照 `skills/shiye/SKILL.md` 走，一期一个会话，停在书单和方案两处等你；你在 app 里说的每句话送回同一个会话。后端自己只管登录、拉笔记、传话，和把工作目录里的文件给你看。给 agent 的附加交代在 `server/agent.md`。

## 装

要 Python 3.10 以上、WeasyPrint 要的系统库（Pango、fontconfig）、装好并登录过的 Claude Code。

```bash
python3 -m venv ~/shiye-venv && . ~/shiye-venv/bin/activate
pip install -r requirements.txt -r server/requirements.txt
bash scripts/fetch-fonts.sh
mkdir -p ~/shiye-home && cd ~/shiye-home
python3 <skill>/run.py init
python3 <skill>/run.py serve          # 只听 127.0.0.1:8787
```

第一次装好，在仓库目录里跑一次 `python3 -m server.selfcheck`：它真的启动一次 Claude Code，验它读不到凭证、写不出工作目录。

服务要在这个 venv 里启动，agent 跑 `python3` 用的也是它。

手机要能打开，在前面放一层 HTTPS：Tailscale 的 `tailscale serve 8787`，或者你自己域名的反向代理。不要直接把 8787 开到公网。

## 要知道的

- 登录口令和各来源的 key 在 `~/.config/shiye/env`，不在工作目录里，agent 不许读。换口令就改 `SHIYE_APP_KEY` 再重启，所有设备要重新登录。
- 已经在工作目录 `.env` 里填过 key 的，搬到这个文件，或者用 `SHIYE_ENV` 指过去。
- agent 只能跑 `run.py` 的做书命令，只能写工作目录，不能上网：`fetch` 只认书库刚给过的链接，排版时也不取外面的图。它唯一能往外说话的地方是你接的书库（搜书名）和 Claude 本身。
- 环境里有 `ANTHROPIC_API_KEY` 时 Claude Code 会按 API 计费。用订阅就不要设它。
- 找不到 Claude Code 时用 `SHIYE_CLAUDE` 写明路径；默认会找 PATH 和 `~/.local/bin`。
- `SHIYE_MODEL` 可以指定模型，不设就用 Claude Code 的默认。
- 同时只做一期。服务重启过，app 会说这一步没做完，点「接着做」续上。
- 不用后端也能看流程：把 `app/index.html` 里的 `api.js` 换成 `api.demo.js`，里面是示例数据。
