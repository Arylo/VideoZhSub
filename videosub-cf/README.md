# videosub-cf

VideoZhSub 翻译记忆的远端同步服务：Hono + Cloudflare Workers，数据在 D1，鉴权 token 只在 KV。
只提供 JSON API（`/health` 与 `/sync/*`），没有页面、静态资源或业务数据缓存。

协议只有这一份；客户端怎么用账本、主流程何时同步，见
[`videosub/docs/sync.md`](../videosub/docs/sync.md)。

架构与数据：[云端架构](docs/architecture.md) · [数据库结构](docs/database.md) ·
[项目总架构](../docs/architecture.md) · [总流程图](../docs/workflow.md)。

## 部署

需要 Node.js 22.12+。仓库根目录先安装依赖并创建资源（只需一次）：

1. `npm ci`
2. `npx wrangler d1 create videosub`，记下返回的 Database ID。
3. `npx wrangler kv namespace create KV`，记下返回的 Namespace ID。

把两个 ID 放进当前环境变量，不要写进仓库：

```sh
export D1_DATABASE_ID=<database_id>
export KV_NAMESPACE_ID=<namespace_id>
```

在仓库根目录生成部署配置。`devops` 的 build 从 `wrangler.toml` 模板渲染出
`wrangler.deploy.toml`（已被 `.gitignore` 忽略）：

```sh
npm run build -w devops
```

首次部署还要在 `videosub-cf/` 下用生成的配置应用迁移、写入 token：

```sh
cd videosub-cf
npx wrangler d1 migrations apply videosub --remote -c wrangler.deploy.toml
npx wrangler kv key put --binding KV token "<secret>" --remote -c wrangler.deploy.toml
cd ..
```

然后回仓库根目录部署 Worker：

```sh
npm run deploy:cf
```

`npm run deploy:cf` 只部署 Worker，不生成配置；需要重新生成时先运行 `npm run build -w devops`。
`wrangler.toml` 是仓库内模板，`REPLACE_WITH_*` 占位保持原样，真实 ID 只来自环境变量；不要把真实 token 写进仓库。
KV 的 `token` 值可以用逗号或换行分隔多个 token，便于轮换；轮换只改 KV，不用重新部署。

### Cloudflare Workers Builds

连接 Git 仓库，根目录保持为仓库根目录。Build command 用 `npm ci && npm run build -w devops`，
Deploy command 用 `npm run deploy:cf`，并在 Build variables 中设置 `D1_DATABASE_ID`、`KV_NAMESPACE_ID`。
D1/KV 的首次创建、远端迁移和 `token` 写入仍按上面的命令手动完成；部署认证由 Workers Builds 提供。

本地检查：在仓库根目录运行 `npm test`、`npm run lint`；本地 D1 迁移在 `videosub-cf/` 下运行
`npx wrangler d1 migrations apply videosub --local`。

## 数据与流

表结构一表一文件在 `src/db/schema/`：`line`、`tr`、`best`、`model`、`rev`。
`model` 以适配器声明的 26 位 ULID `id` 为主键、`name` 唯一。`migrations/` 中的 SQL 由
`wrangler d1 migrations apply` 应用；需要变更结构或初始模型目录时追加新迁移，不改已执行的迁移。

- `line`：`id` 是客户端现有的 `md5(源语种|目标语种|规范化原文)`；同一 id 的 `src_text` /
  `src_lang` / `tgt_lang` 不可变，`created_at` 只是创建时间元数据（重复推送不覆盖已有值）。
- `tr`：主键 `(line_id, model_id)`；`engine` 只是普通字段。删除不同步，本地旧数据不会被远端删除。
- `best`：服务端在每次接受 `tr` 后重新择优得到，客户端不写。
- `model`：主键 `id`（适配器声明的 26 位 ULID，非空）、`name` 唯一；服务端维护目录，客户端只拉不推。部署种子已经带有一个 `model` rev。
- `rev`：`(id INTEGER PRIMARY KEY AUTOINCREMENT, rev TEXT NOT NULL UNIQUE, source TEXT NOT NULL, created_at INTEGER NOT NULL)`。
  `id` 只负责同流内的先后；`rev` 是给客户端的 ULID 标识，顺序不能按 ULID 字符串比较。表只记编号元数据，不保存历史行内容。

流名（`source`）是 `line`、`best`、`model`、`tr:<modelId>`。`line` / `best` / `model` 各一条流；
每个模型一条 `tr` 流。`tr` 的所有接口都必须带顶层 `modelId`，其它表不能带。

每次推送请求协议最多 1000 行，云端内部按每批最多 250 行顺序拆分写入。每个内部批里**实际发生写入**的行共用一个新分配的 ULID，不同批各自分配 rev；没有实际写入（全部 `unchanged`/`conflict`/`rejected` 或空批）就不发新 rev。`pull` 只返回**当前仍指向该 rev** 的行；已被新 rev 覆盖的行不出现在旧 rev 里，旧 rev 可以返回空 `rows`。因此不保存历史版本，也不需要回放旧内容。

`tr` 合并规则（拉取应用和有效推送裁决共用）：`score` 高的胜出，历史 `NULL` 低于任何有分数的版本；同分比业务字段 `updated_at`，严格较新的胜；还相同则内容完全一致为 `unchanged`，否则保留服务端现有行。新推送的 `tr` 译文须至少含一个 Unicode 文字或数字（Letter / Number，`\p{L}` / `\p{N}`）；文字包括汉字、日文假名及各语种字母，不限英文。空串、纯空白、全标点、符号或表情逐行拒绝（`invalid_translation`），数字有效，不修改原文。译文有效后，只有有限数值且位于 `[0, 100]`（含端点，`0` 有效）的 `score` 才有效；缺失、`null`、非数值、`NaN`/`Infinity` 等非有限数和越界值都只拒绝该行（`invalid_score`），不参与合并，有效行照常处理；历史 `NULL` 行仍可拉取。`line` 同 id 但 `src_text` / `src_lang` / `tgt_lang` 不同是 `400`，整批不改写；只有 `created_at` 不同按 `unchanged` 处理并保留服务端原值。`best` 来自入口已校验通过的有效译文；无效译文不落入 `tr`，也不触发 best 重算。重算只从 `score` 有限且位于 `[0, 100]` 的 `tr` 中择优：最高 `score`，同分取 `updated_at` 较新，仍相同保留当前 best；还没有 best 时按确定的 `model_id` 顺序。只有最佳行实际变化才更新该 best 的 rev；同一批 tr 引起的全部 best 变化共用一个新 `best` rev，不变就不发 rev。

## API

所有 JSON 响应使用同一个信封：

```json
{ "status": 200, "message": "ok", "data": {} }
```

成功时 HTTP 状态码和 `status` 都是 `200`，`message` 是 `"ok"`，业务字段放在 `data` 中。
失败时 `status` 与 HTTP 状态码一致，`message` 说明原因，`data` 是 `null`。

统一以 `Authorization: Bearer <token>` 鉴权；`GET /health` 是唯一不需要鉴权的接口，成功时 `data` 是 `null`。
缺失或空鉴权头、格式合法但无效的 token 返回 `401 {"status":401,"message":"unauthorized","data":null}`；
鉴权头格式错误（如非 Bearer、缺少 token 或含非法字符）返回 `400 {"status":400,"message":"unauthorized","data":null}`；
不存在的路由返回 `404 {"status":404,"message":"not_found","data":null}`。
`/sync/*` 用 `Content-Type: application/json`，请求体必须是 JSON 对象；校验失败返回
`400 {"status":400,"message":"<具体原因>","data":null}`。`tr` 推送中的无效译文字符串及无效 `score` 是例外：按下述规则逐行拒绝，不整批 `400`；非字符串 `text` 仍属畸形字段。顶层 `table` 为 `line|tr|best|model` 之一。
业务行的 `created_at` / `updated_at` 是 Unix 秒，可为小数；`rev.created_at` 是服务端记录编号创建时间的 Unix 整数毫秒。行字段用 snake_case。

### 错误信封与 D1 每日配额

成功响应与既有 `400` / `401` / `404` / `500` 响应保持原样（没有 `code`）。配额错误沿用错误信封并
固定 JSON 键顺序 `status`、`message`、`code`、`data`。Worker 会把 D1 免费版每日配额耗尽识别为终态：
HTTP 状态码 `429`，信封 `status` 为数字 `429`，`code` 为 `"d1_daily_quota_exceeded"`，`data` 为
`null`，不新增 `Retry-After` 或其它自定义重置响应头。读写共用同一个 `code`，只由 `message` 区分：

```text
{"status":429,"message":"D1 free tier daily row write limit reached; resets at 00:00 UTC (08:00 Beijing time)","code":"d1_daily_quota_exceeded","data":null}
```

读配额只把 `message` 中的 `write` 换成 `read`：

```text
{"status":429,"message":"D1 free tier daily row read limit reached; resets at 00:00 UTC (08:00 Beijing time)","code":"d1_daily_quota_exceeded","data":null}
```

写配额响应体是 156 字节、读配额是 155 字节（UTF-8，紧凑 JSON，无空格）。所有经过 Worker `onError`
的 D1 每日配额异常都按此返回，不限于 `/sync/push`：`/sync/stat`、`/sync/pull` 也可能撞上读配额或
当日已有写入限额。`onError` 只按官方错误原文识别，不把 `7500`、`overloaded`、超时、`SQLITE_BUSY`、
约束失败、存储上限或一般 `D1_ERROR` 当作配额；这些未处理异常仍是 `500 internal_error`，其它状态码
保持不变。

Cloudflare Workers Free 的 D1 配额是账户级：**rows written 100,000/天、rows read 5,000,000/天**
（2026-12-26 核对，最新数值以 [D1 Pricing](https://developers.cloudflare.com/d1/platform/pricing/) 为准）。
每天 **UTC 00:00（北京时间 08:00）**重置。写入按被 `INSERT` / `UPDATE` / `DELETE` 写到的行计，更新
索引列也会额外计行；一次 250 行 `tr` push 还会写 `best`、`rev`，实际 rows written 高于待推行数。
免费版触达限额后所有 D1 查询失败直到次日 UTC 00:00，所以读配额耗尽也可能在 push 时出现；配额是否
按失败回滚的行计费官方未说明，本服务不依赖这一点，也不主动计数或预检。Paid 计划没有每日硬停。

配额失败可能发生在多批 push 的后续批：此前已提交批次的写入与 rev 保留，失败批回滚，整个响应是上面的
`429` 错误信封且没有 `results` 回执；跨批仍非原子，后续重跑沿用下文的幂等重推规则。客户端如何识别与
停手见 [`videosub/docs/sync.md`](../videosub/docs/sync.md)。旧 Worker 的 `500` 对新客户端仍是普通
服务端错误；旧客户端收到 `429` 按普通 4xx 立即失败，不重试。两侧可独立回滚。

本地 Vitest/Miniflare 的 D1 是单个本地 SQLite，无法复现 Cloudflare 账户级免费版每日计数、耗尽后的
真实报错文本与全查询失败行为；`test/server.test.ts` 在本地 Hono 应用中给测试 `env.DB` 的
`prepare` / `batch` 注入模拟的官方 `D1_ERROR`（含 `workerd` 的 `cause` 包装），并用 `Proxy` 包装
`env.DB.batch` 让首批真实提交、第二批抛写配额错误；`src/utils/d1-quota.test.ts` 另用表驱动单测
覆盖官方原文与负例。这些测试验证全局 `onError`、精确 429 响应与多批部分成功，不代表线上已实际
耗尽配额。

### `POST /sync/stat`

```json
{"table":"line","localRev":null}
{"table":"tr","modelId":"01M9YH80Y1A0S9ZPD3YYDS84NQ","localRev":"01..."}
```

只返回该流在 `localRev` 之后的**第一条**编号：

```json
{ "status": 200, "message": "ok", "data": { "nextRev": "01..." } }
```

没有下一条时 `data` 是 `{"nextRev":null}`。不返回最新编号、数量、落后条数或时间。
`localRev` 可以省略或为 `null`，表示从这条流的开头找；给了就必须是该流合法的已有 rev，否则 `400`。
它只说明“下一条”，不能替代客户端 `pull` 后发现某条编号本地已经完整拥有而继续 `stat`。

### `POST /sync/pull`

```json
{ "table": "tr", "modelId": "01M9YH80Y1A0S9ZPD3YYDS84NQ", "rev": "01...", "cursor": null }
```

`rev` 必填且必须属于当前流；`cursor` 是上一页返回的续页键，首页省略或 `null`。
返回：

```json
{
    "status": 200,
    "message": "ok",
    "data": {
        "rows": [
            {
                "line_id": "...",
                "model_id": "...",
                "engine": "...",
                "text": "...",
                "score": 0.8,
                "created_at": 1767225600,
                "updated_at": 1767225601
            }
        ],
        "cursor": null,
        "nextRev": "01..."
    }
}
```

- 每页最多 1000 行，按行主键升序（`line.id`、`tr.line_id`、`best.line_id`、`model.id` 在各自流内）。
- 只取 `rev` 列等于请求 `rev` 的当前行。已被覆盖的行不会出现；旧 `rev` 可以只有 `rows: []`。
- 还有下一页时 `cursor` 是非空字符串、`nextRev` 为 `null`；最后一页 `cursor` 为 `null`，`nextRev` 才是该流中紧随这条 `rev` 的下一条或 `null`。
- 返回行不带 `rev` 字段；`tr` 带 `model_id`。其它字段与本地表一致。
- 客户端必须把同一 `rev` 的全部分页取完才算拿到一条完整修订；任意一页失败就整条重来。

### `POST /sync/push`

只接受 `line` 或 `tr`。请求一次一个流、最多 1000 行，超过协议上限返回 `400`；空数组合法但无写入。请求超过 250 行（`MAX_PUSH_ROWS`，与客户端推送分页默认一致）时，云端按每批最多 250 行顺序拆分写入，每批独立事务并各自分配 rev，回执按请求顺序合并返回。

```json
{"table":"line","rows":[{"id":"...","src_text":"...","src_lang":"ja","tgt_lang":"zh","created_at":1767225600}]}
{"table":"tr","modelId":"01M9YH80Y1A0S9ZPD3YYDS84NQ","rows":[{"line_id":"...","engine":"qwen3","text":"...","score":0.8,"created_at":1767225600,"updated_at":1767225601}]}
```

`tr` 行可以省略 `model_id`；若给出，必须等于顶层 `modelId`。同一批里 `line.id` 或 `tr.line_id` 不能重复。
`line.src_text` 必须至少含一个 Unicode 文字或数字（Letter / Number，判定同下文 `tr.text`）。
空串、仅空白、标点、符号或表情的原文只拒绝该行（`reason: "invalid_source"`），不裁剪或改写原文。
`line.src_lang` 与 `line.tgt_lang` 必须是 2–3 个小写字母的短语种码（如 `ja`、`eng`），
或 `xxx_Xxxx` 形式的 FLORES 码（如 `jpn_Jpan`、`zho_Hans`）；其它值只拒绝该行（`reason: "invalid_language"`）。
同一行原文和语言同时无效时，`invalid_source` 优先于 `invalid_language`。
`tr.text` 必须是字符串，且至少含一个 Unicode 文字或数字（Letter / Number，`\p{L}` / `\p{N}`）。
文字包括汉字、日文假名及各语种字母，不限英文；纯数字也有效。`你好！`、`こんにちは……` 这类文字与标点混合的译文有效。
空串，或只有空白、标点、符号、表情而不含文字或数字的字符串，仅拒绝该行（`reason: "invalid_translation"`），不裁剪或改写原文。
译文和分数同时无效时，`invalid_translation` 优先于 `invalid_score`。
`tr` 的有效 `score` 必须是有限数值且在 `[0, 100]` 内（含端点，`0` 与 `100` 有效）。缺失、`null`、非数值、
`NaN`/`Infinity` 等非有限数值（含 JSON 的 `1e999`）以及越界值（如 `-0.01`、`101`、`100.0001`）都仅拒绝该行
（`reason: "invalid_score"`）；被拒绝的行不写 tr、不重算该行 best、不发 rev，有效行照常处理。其它畸形数据
（如非法字段、重复 id 或 `model_id` 不匹配）仍返回 `400`，
整批不写入；逐行拒绝不豁免其它字段校验。
`line` 的 `id` 与原文内容由客户端生成；同 id 的 `src_text` / `src_lang` / `tgt_lang` 已存在后不可改，
`created_at` 不参与身份比较且重推不覆盖服务端值。`best` / `model` 不在推送范围内。

返回：

```json
{
    "status": 200,
    "message": "ok",
    "data": {
        "rev": "01...",
        "results": [
            { "id": "...", "status": "written", "rev": "01..." },
            { "id": "...", "status": "conflict", "rev": "01..." },
            { "id": "...", "status": "rejected", "reason": "invalid_translation", "rev": null },
            { "id": "...", "status": "rejected", "reason": "invalid_score", "rev": null }
        ]
    }
}
```

- `results` 与请求 `rows` 等长且顺序对应；每项含 `id`（line 的 `id` 或 tr 的 `line_id`）、
  `status`（`written|unchanged|conflict|rejected`）、`rev`，仅 `rejected` 另带 `reason`。不返回胜出行内容；冲突行要用它的 `rev` 另行 `pull` 当前值。
- `written`：这次确有插入或实际更新，得到所在内部批的新 rev；同一内部批的 `written` 行共用一个 rev，不同批各自分配 rev。
- `unchanged`：同样的内容已在服务端，返回它原来的 `rev`；不产生新 rev。
- `conflict`：新值不能覆盖现有服务端版本，返回服务端当前胜出行的 `rev`；不写入、不产生新 rev。
- `rejected`：`line` 的无效原文（`invalid_source`）或无效语言（`invalid_language`）；`tr` 的无效译文（`invalid_translation`）或无效分数（`invalid_score`）。`line` 先检查原文再检查语言；`tr` 先检查译文再检查分数。被拒行的 `rev` 为 `null`，不写该行或重算 best、不发 rev，也不要求客户端回拉；不拒绝整批，其它有效行照常处理。
- 顶层 `rev` 取最后一个产生写入的内部批次编号；全部批次均为 `unchanged`/`conflict`/`rejected` 或无写入时为 `null`。**客户端须逐条处理回执；仅 `written` / `unchanged` 按 `results[i].rev` 写回，`conflict` 留作补拉线索，`rejected` 不写回编号；不能把顶层 rev 套给所有行。**
- 每个内部批在各自的 D1 batch 事务内完成数据行（含 `line` 的写入前冲突校验）、`best` 重算、相关 `best` 行及其 rev、`rev` 表元数据；任意一步失败该批全部回滚。`line` 批内有冲突（包括并发写入造成的冲突）时返回 `400`、该批不落库、不发 rev。**跨批非原子**：请求超过 250 行时，若后续批失败返回错误，先前已提交批次不回滚；这是已知限制。恢复时按原样重推整批是幂等的（已写入且内容相同的行返回 `unchanged` 并带回原 rev），冲突行按现有 rev 另行 `pull` 后修正。重复推同一内容不会新发编号。
- D1 每日配额耗尽也属于上述后续批失败：Worker 返回 `429` 固定配额信封（见「错误信封与 D1 每日配额」），不返回已提交批次的 `results`；先前批次的写入和 rev 保留，客户端下一轮可从已提交的 rev 恢复，未提交尾批按待推集合继续。

## 客户端调用次序

`stat` → 有 `nextRev` 才 `pull`；`pull` 完整成功后再 `stat` 下一条。
没有变化时只发 `stat`，不发 `pull`。同步的具体时机和本地账本见
[`videosub/docs/sync.md`](../videosub/docs/sync.md)。

## 实现与测试

- 入口 `src/index.ts`；控制器在 `src/controllers/`；Hono 中间件在 `src/middlewares/`
  （`context-storage`、`bearer-auth`、`request-id`、`logger`、`etag`；etag 只对 GET/HEAD 生效，
  所以目前只作用于 `/health`，不做业务缓存）。`context-storage` 最先注册，请求内可用
  `src/utils/context.ts` 的 `getContext()` / `getEnv()` / `getDB()` / `getKV()` 读取请求上下文和绑定；
  服务函数不接收 db/binding 参数，直接调用 `src/db/index.ts` 的 `getDatabase()`（基于 `getDB()`）。
- 读取、按类型取行和推送写入都用 Drizzle（`src/db/schema/*.ts`、`src/services/pull.ts`、
  `src/services/revs.ts`、`src/services/push.ts`）。`push` 先按表解析校验整次请求，再按
  `MAX_PUSH_ROWS`（250）切片逐批顺序调用单批写入；每批各自执行一个 Drizzle `db.batch()`，
  用 `insert`、`onConflictDoUpdate` 和必要的 `sql` 片段表达条件写入。`tr` 写入与 `best` 重算
  都按整批 JSON（`json_each`）合并为单条批量语句：本批行 upsert 仍只在分数更高或同分更新时间
  更新时覆盖，本批全部 `line_id` 的 best 用窗口函数一次择优并只更新实际变化的行；语句数不随
  行数线性增长。两条 `rev` insert 与按 `READ_CHUNK` 分块的 readback 仍在同一事务批次中；
  顶层 `rev` 取最后一个非空批次编号。
- 服务端只在 D1 保存当前行与 `rev` 元数据；不保存历史快照，不按时间窗口分片，不提供旧 `/check` 接口。
- KV 只保存 `token`。`GET /health`、`POST /sync/stat`、`POST /sync/pull`、`POST /sync/push` 是全部路由。
- 测试：所有测试文件都用 `.test.ts` 后缀。`test/*.test.ts` 是走 Worker HTTP 壳的集成测试；只测单个源文件的单元测试放在源文件隔壁的 `<同名>.test.ts`
  （如 `src/utils/context.test.ts`）。Vitest + `@cloudflare/vitest-plugin`，迁移由 `test/apply-migrations.ts` 灌入。
  D1 配额分类器与固定 payload 的单元测试在 `src/utils/d1-quota.test.ts`；全局 `onError` 的 429、非配额
  500 与多批部分成功在 `test/server.test.ts` 中通过注入模拟 D1 错误验证（见上文本地限制）。
