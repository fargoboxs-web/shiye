# 做书台

给很多人用。用户打开你发的链接，粘一个小红书主页链接，就开始做第 1 期；其余都在后台。

手机上用的 app（`app/`）和它的后端（`server/`）。前后端分开：页面只认 `app/api.js` 里的几个接口，后端只出 JSON、页图和 PDF。

选书、选篇、导语、刊名、封面都由 agent 做。后端启动 Claude Code，让它照 `skills/shiye/SKILL.md` 走，一期一个会话，停在书单和方案两处等你；你在 app 里说的每句话送回同一个会话。后端自己只管登录、拉笔记、传话，和把工作目录里的文件给你看。给 agent 的附加交代在 `server/agent.md`。

## 装

要 Python 3.10 以上、WeasyPrint 要的系统库（Pango、fontconfig）、装好并登录过的 Claude Code。

```bash
python3 -m venv ~/shiye-venv && . ~/shiye-venv/bin/activate
pip install -r requirements.txt -r server/requirements.txt
bash scripts/fetch-fonts.sh
mkdir -p ~/shiye-home && cd ~/shiye-home      # 不能放在仓库里
python3 <skill>/run.py serve          # 只听 127.0.0.1:8787
```

key 写进 `~/.config/shiye/env`，一行一个：`TIKHUB_API_KEY`、`GETNOTE_API_KEY`、`GETNOTE_CLIENT_ID`，有书库再加 `BOOKS_MCP_URL`，它要 key 才加 `BOOKS_MCP_KEY`。第一次启动会在里面生成邀请码 `SHIYE_INVITE`，把 `https://<你的网址>/?i=<邀请码>` 发给要试的人。

第一次装好，在仓库目录里跑一次 `python3 -m server.selfcheck`：它真的启动一次 Claude Code，验它读不到凭证、写不出工作目录。

服务要在这个 venv 里启动，agent 跑 `python3` 用的也是它。

手机要能打开，在前面放一层 HTTPS：Tailscale 的 `tailscale serve 8787`，或者你自己域名的反向代理。不要直接把 8787 开到公网。

## 要知道的

- 做一期要花你的钱，所以没有邀请码开不了新的；最多开几个人用 `SHIYE_LIMIT` 改，默认 20。换邀请码就改 `SHIYE_INVITE` 再重启，已经在用的人不受影响。
- 小红书主页谁都能粘，所以不拿它当身份。每个人开户时生成一把钥匙，在他手机的 cookie 里；换手机用「做好的」里的「复制我的链接」。钥匙丢了就只能重新开始，还没有手机号找回。
- key 不在任何人的工作目录里，agent 不许读，页面上也不出现。
- agent 只能跑 `run.py` 的做书命令，只能写工作目录，不能上网：`fetch` 只认书库刚给过的链接，排版时也不取外面的图。它唯一能往外说话的地方是你接的书库（搜书名）和 Claude 本身。
- 环境里有 `ANTHROPIC_API_KEY` 时 Claude Code 会按 API 计费。用订阅就不要设它。
- 找不到 Claude Code 时用 `SHIYE_CLAUDE` 写明路径；默认会找 PATH 和 `~/.local/bin`。
- `SHIYE_MODEL` 可以指定模型，不设就用 Claude Code 的默认。
- 所有人排一条队，同时只有一个 agent 在做；机器大了用 `SHIYE_PARALLEL` 加。服务重启过，app 会说这一步没做完，点「接着做」续上。
- 不用后端也能看流程：把 `app/index.html` 里的 `api.js` 换成 `api.demo.js`，里面是示例数据。

## 每个人的东西怎么分开

```
~/shiye-home/
  who/<编号>.json        钥匙的哈希、小红书主页、哪天开的
  shiye.db               数据库：所有人转下来的收藏文字，每行写明是谁的（server/store.py）
  people/<编号>/         这个人的工作目录：inbox/ books/ issues/ work/ reader.md
```

- 接口先认钥匙，再打开这把钥匙自己的目录；请求里没有「看谁的」这个参数。
- agent 的读写范围是这一个目录。它跑的 `run.py` 还有一道拦（`zine/fence.py`）：别人的目录、家目录里的文件，换什么写法传进去都打不开。
- 用户点「删掉我的全部东西」，数据库里的、目录里的、Claude Code 留的会话记录都删。
- 所有人的收藏现在都经同一个 Get笔记 账号转写，只按笔记编号取回，不会串。每条取完就把新建的那条笔记移进 Get笔记 的回收站，没删成的下次接着删；账号里原来就有的不动。

## 第一期、第二期、第三期

- 一做好，数据库里那时已有的收藏都记上这一期，下一期只从新存的里面找书。不看时间，因为小红书只给发布时间。
- 取收藏时翻到以前取过的就停，不重复付钱；没转成的下次再试，最多三次。
- 开始新一期时，把以前每期的刊名、选过的章和用户的意见交给 agent。选了印过的章，后端会拦下来。
- `reader.md` 一直跟着这个人，每期更新。

## TikHub 取不到收藏时

`get_user_faved_notes` 是 TikHub 唯一能取收藏的接口，2026-12-28 起一直回 400。修好以前有两个办法：填 `JUSTONE_API_TOKEN`（备用接口，没用真 token 试过）；或者手工给列表：把 `{"id": "<24 位笔记 ID>", "type": "video" 或 "post", "display_title": "…", "fav_rank": 1}` 一行一条写进这个人的 `inbox/.favs.jsonl`，在 app 里点「接着做」。转文字、删笔记、存数据库都照常，用完这个文件就删掉。
