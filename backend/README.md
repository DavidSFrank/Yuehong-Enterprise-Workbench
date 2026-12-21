# 客户管理工作台 · 后端 v0.1（依据 v2.4）

交付日期：2026-12-21。基线：`客户管理工作台-原型-v2.4.html`，git blob `7670b8fa`。

## 怎么运行

只用 Python 3 标准库，不需要安装依赖。

```
python3 server.py --port 8787 --reset   # 用 v2.4 样例数据建库并启动
python3 test_backend.py                 # 自检，使用独立的 test.db
```

启动后访问 `http://127.0.0.1:8787/`。数据库文件是 `crm.db`（SQLite）。

## 文件

| 文件 | 内容 |
|---|---|
| `schema.sql` | 9 张表：members、customers、contacts、opportunities、payment_installments、events、event_comments、event_files、tasks，另有 counters |
| `seed.json` | 从 v2.4 原型原样抽出的样例数据 |
| `crm.py` | 存储与业务规则 |
| `server.py` | HTTP 接口 |
| `test_backend.py` / `test_backend.out` | 自检脚本与实际输出 |
| `queries.sql` / `queries.out` | 核对查询与结果行 |

## 接口

金额在接口和库里都是整数分，前端在边界换成元。

读取：
- `GET /members`
- `GET /customers`：按原型数组顺序，含带 id 的联系人
- `GET /customers/{id}`：含联系人、该客户的商机、待办
- `GET /customers/{id}/events`：按时间倒序，同一分钟后写入的在上
- `GET /opportunities?line=`：返回 customerId、stage、line、days、amount、paid、contractTotal 等
- `GET /opportunities/{id}`：含回款计划和关联事件
- `GET /events?order=array|time`：跨客户事线。默认 `array` 按原型 EVENTS 数组顺序，首页「最近动态」取前 6 条；`order=time` 按时间倒序，供「最新事件流」取前 12 条
- `GET /tasks?line=&done=`
- `GET /overview`：首页指标，recentEvents 按数组顺序取前 6 条

写入（覆盖原型 17 个动作）：
- `POST /customers`
- `PATCH /customers/{id}`
- `PATCH /customers/{id}/line`
- `PATCH /customers/{id}/size`
- `POST /customers/{id}/contacts`
- `PATCH /customers/{id}/contacts/{contactId}`
- `DELETE /customers/{id}/contacts/{contactId}`：按 id 删除
- `POST /customers/{id}/opportunities`
- `POST /opportunities/{id}/stage`：body 为 toStage、why、source（drag / oppDetail / custDetail）。拖到签约阶段时返回 `needsSign: true`，不改阶段，由前端打开签约登记
- `POST /opportunities/{id}/sign`：contractAmount、firstPaid、periods、signDate、note，金额为分
- `POST /opportunities/{id}/payments`：idx、amount（分）
- `POST /customers/{id}/events`：entry 为 composer（事线输入框）或 note（记录抽屉）
- `POST /tasks/{id}/complete`
- `POST /customers/{id}/tasks`
- `POST /events/{id}/comments`
- `POST /files`：multipart 上传，或原始字节加 `?name=文件名`；返回附件 id，供上面两类记录引用
- `GET /files/{id}/content`：下载附件

事件圆点颜色不存，返回时按类型推出：create 为 first；talk、visit、touch 为 blue；doc 为 teal；task 为 amber；stage、deal 为 green；risk 为 rose。

错误返回 `{"error": "原因"}`，状态码 400 或 404。允许跨域。

## 照原型现状实现、但仍属未决的地方

- 已签约商机被拖回在谈阶段：现在照原型允许。未决，未确认。
- 已签约商机再次签约：签约接口现在照原型不拦截。未决。
- 同一分钟内的先后：现在照 v2.4，后写入的在上。最终规则等哲也定。
- 事线日期没有年份，排序按原型的字符串比较。
- 新建客户只校验名称，设置页列的 6 个必填项没有强制。
- 没有登录和权限，人工操作的记录人固定为「陈默」，系统事件为「系统」。
- 附件暂存在服务端本地 `files/` 目录，正式存储方案未决。
- 已签约样例 o6 没有回款计划，照原型不能登记回款。

## 已知的原型行为

四期按季度顺延到期日时，原型直接拼接日期，不校正月末。例如 2026-11-30 签约，第 2 期到期日为 `2027-02-30`。后端照原型保留，没有改。
