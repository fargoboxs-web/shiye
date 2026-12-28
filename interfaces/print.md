# 印和寄

拾页做到成品为止，印刷和寄送是另一个服务。两边只靠这份约定往来，互不看对方的数据库和代码。字段见 `schemas/print-order.schema.json`。

状态：约定已定，两边都还没有实现。

## 下单：拾页 → 印寄

`POST <印寄服务>/orders`，用户点了「寄给我」才发。

```json
{"order_id": "ord_20261228_7f3a", "issue_id": "iss_20261228_91bc", "copies": 1,
 "book": {"title": "信步", "trim": "A5", "pages": 88, "binding": "perfect", "cover_finish": "matte",
          "pdf_url": "https://…", "sha256": "…", "expires_at": "2027-01-04T00:00:00+08:00"},
 "ship_to": {"name": "…", "phone": "…", "country": "CN", "region": "上海市", "city": "上海市", "district": "…", "address": "…", "postcode": "…"}}
```

- `order_id` 由拾页生成。同一个 `order_id` 发两次只算一单，印寄那边原样返回第一次的结果。
- `pdf_url` 是会过期的下载链接。下载后核对 `sha256`，对不上就回 `failed`，不要印。
- `pages` 是 PDF 总页数，封面和封底各算一页。
- 立刻回 `{"order_id": "…", "status": "accepted"}`，不等印完。印不了就回 `failed` 和原因。
- 笔记、收藏、小红书账号都不传。印寄那边只知道印什么、寄给谁。

## 回报：印寄 → 拾页

`POST <拾页>/api/print/events`，每次状态变化发一条。

```json
{"event_id": "evt_01", "order_id": "ord_20261228_7f3a", "status": "shipped", "at": "2027-01-02T10:00:00+08:00",
 "carrier": "顺丰", "tracking_no": "…", "reason": null}
```

| `status` | 意思 | 用户看到 |
|---|---|---|
| `accepted` | 收到了 | 准备去印 |
| `printing` | 在印 | 正在印 |
| `shipped` | 寄出，带 `carrier` 和 `tracking_no` | 在路上，可以查快递 |
| `delivered` | 签收 | 到了 |
| `failed` | 没印成或没寄成，带 `reason` | 我们在处理。`reason` 只给运营看 |

- 同一个 `event_id` 可能收到不止一次，只认第一次。先后顺序以 `at` 为准。
- 拾页没回 2xx，就隔一会儿再发，直到收到为止。

## 两边怎么互相认得

两个方向都用各自的密钥给请求体签名：`X-Signature: sha256=<HMAC-SHA256(密钥, X-Timestamp + "." + 请求体)>`，带 `X-Timestamp`，差五分钟以上不收。密钥放服务器环境里，不进仓库。

## 现在的成品还缺什么

PDF 是一整份，A5，没有出血，封面封底各自一页。胶装厂通常要分开的内页和带书脊的封面展开图（见 `../rules/typesetting/printing.md`）。引擎能出的时候，在 `book` 里加 `inner_pdf_url` 和 `cover_spread_pdf_url`，原来的字段不变。
