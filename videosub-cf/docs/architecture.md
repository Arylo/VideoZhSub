# 云端架构

> [← 返回 README](../README.md) · [云端数据库结构](database.md) · [客户端同步流程](../../videosub/docs/sync.md) · [项目总架构](../../docs/architecture.md)

`videosub-cf` 是部署在 Cloudflare Workers 上的无状态 JSON 服务：Hono 负责 HTTP 路由和中间件，
Drizzle 负责读写与推送的原子事务；D1 保存业务数据，KV 只保存 bearer token。
没有页面、静态资源、定时任务或后台消费者。

## 组件与请求路径

```mermaid
flowchart LR
    subgraph CLIENT["本机 Python 客户端（可选）"]
        CSYNC["pipelines/sync_remote.py<br/>拉取时机、账本、冲突修复"]
        CREMOTE["services/remote.py<br/>urllib · 120 秒超时 · 重试 · 配额一次识别"]
    end

    subgraph WORKER["Cloudflare Worker<br/>src/index.ts"]
        subgraph HTTP["HTTP 外壳"]
            HONO["Hono 应用与全局中间件<br/>context-storage → request-id → logger → etag<br/>notFound / onError"]
            HEALTH["GET /health<br/>controllers/health.ts<br/>免鉴权"]
            AUTH["bearer-auth<br/>middlewares/auth.ts"]
            BODY["jsonBody · Hono validator<br/>middlewares/json-body.ts<br/>JSON 对象校验"]
        end

        subgraph CTRL["同步控制器 controllers/sync.ts"]
            RSTAT["POST /sync/stat"]
            RPULL["POST /sync/pull"]
            RPUSH["POST /sync/push"]
        end

        subgraph SERVICES["services/"]
            STREAMS["streams.ts<br/>表、模型和可选字符串"]
            REVS["revs.ts<br/>requiredRev · stat · nextRevFor"]
            PULLSV["pull.ts<br/>按 rev 与主键游标读当前行"]
            VALIDATORS["push.validators.ts<br/>line / tr 行校验、批次上限"]
            PUSHSV["push.ts<br/>候选 ULID、条件写入、重算 best"]
        end

        subgraph ACCESS["数据访问 src/db/"]
            DRIZ["Drizzle ORM<br/>schema/*.ts"]
        end
    end

    D1[("D1 · videosub<br/>line · tr · best · model · rev")]
    KV[("KV · token")]
    ULID["ulid 库"]

    CSYNC --> CREMOTE
    CREMOTE -->|"HTTPS POST JSON<br/>Authorization: Bearer"| HONO
    HONO --> HEALTH
    HONO -->|"/sync/*"| AUTH
    AUTH -->|"读 token"| KV
    AUTH --> RSTAT
    AUTH --> RPULL
    AUTH --> RPUSH
    RSTAT --> BODY
    RSTAT --> STREAMS
    RSTAT --> REVS
    RPULL --> BODY
    RPULL --> STREAMS
    RPULL --> PULLSV
    PULLSV --> REVS
    RPUSH --> BODY
    RPUSH --> STREAMS
    RPUSH --> INPUTS
    RPUSH --> PUSHSV
    REVS --> DRIZ
    PULLSV --> DRIZ
    PUSHSV --> ULID
    PUSHSV --> DRIZ
    DRIZ --> D1
```

`middlewares/json-body.ts` 导出基于 Hono 库 `validator("json")` 的 `jsonBody` 中间件：要求请求体是
JSON 对象，解析和类型由 Hono 提供，三个控制器用 `c.req.valid("json")` 取得已验证对象。
控制器只做流解析和转发；业务校验和查询在下层：

- **`stat`**：`parseStream` 校验 `table`（`tr` 必须带非空 `modelId`，其他表不能带），
  `revs.stat` 校验传入的 `localRev` 属于本流，再按 `rev.id` 返回本流的下一条编号，不返回行数据。
- **`pull`**：先确认请求的 `rev` 属于当前流，再由 `pull.ts` 用 Drizzle 按主键游标读取
  `rev` 等于该编号的当前行，每页最多 1000 行；最后一页才附上 `nextRev`。`line` / `tr` / `best` / `model`
  各有自己的主键和 Drizzle 表定义，返回前去掉内部 `rev` 列。
- **`push`**：`parseStream` 后由 `push.validators.ts` 校验单流的行和批次上限；`push.ts` 为这次实际写入分配
  ULID（项目引用 `ulid` 库），用 Drizzle 的 `insert`、`onConflictDoUpdate` 和 `sql` 片段表达
  条件写入，把 `best` 重算、相关数据行的 `rev` 和 `rev` 表记录一起放进**同一个 `db.batch()`**，
  然后读回最终行生成逐条 `written` / `unchanged` / `conflict` 回执。D1 的失败会回滚整批；
  HTTP 层不返回胜出行的内容，冲突方需按回执的 rev 再拉当前值。
- **`GET /health`**：唯一免鉴权路由，返回 `{status:200,message:"ok",data:null}`。`etag` 只对 GET/HEAD 生效，所以目前只有
  健康检查会带 ETag/304；业务接口没有响应缓存。

## 中间件与错误

| 层                     | 作用                                                                                                                                                                                                                                                                         |
| ---------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `contextStorage`       | 最先注册；把本次请求的 Hono Context 放进 `AsyncLocalStorage`。请求内任意深度用 `getContext()` / `getEnv()` / `getDB()` / `getKV()`（`src/utils/context.ts`）取上下文和绑定，不必逐层传 `c`；只在请求内有值                                                                   |
| `requestId`            | 沿用调用方的 `X-Request-Id` 或生成一个，并在响应中返回                                                                                                                                                                                                                       |
| `logger`               | 输出方法、路径、状态、耗时；不打印请求体或鉴权头                                                                                                                                                                                                                             |
| `etag`                 | 条件 GET 支持；当前仅作用于 `/health`                                                                                                                                                                                                                                        |
| `auth`                 | 挂在 `/sync/*`；从请求的 Bearer token 与 KV 的 `token` 键比较，支持逗号/换行分隔的轮换 token                                                                                                                                                                                 |
| `notFound` / `onError` | 未匹配路由 `404`、坏 JSON/校验错误 `400` 沿用原错误信封。`onError` 交给 `src/utils/error-handler.ts`：D1 每日读/写配额耗尽经 `src/utils/d1-quota.ts` 分类，按 README 的固定配额契约返回；其它未处理异常仍为统一 `500` 错误信封，失败时 `data:null`。错误契约只在 README 维护 |

`contextStorage` 依赖 Workers 的 `AsyncLocalStorage`；`wrangler.toml` 的
`compatibility_date = "2026-12-01"` 已默认启用 Node.js 兼容，不需要额外加
`nodejs_compat` / `nodejs_als` flag。

业务函数不接收 `c` / `db` / `binding`：要用 D1 时直接调 `src/db/index.ts` 的 `getDatabase()`
（内部即 `database(getDB())`），不同层之间靠请求上下文透传。这些 helper 和 `getContext()` 一样，
只能在请求处理链内调用。

KV 不保存业务数据，D1 也不缓存 token；D1 中是可直接查询/更新的当前行，不是快照日志。
模型以适配器声明的 26 位 ULID `id` 为主键，`name` 唯一；模型流的分页游标也使用 `model.id`。

## 代码边界与测试

| 位置                             | 内容                                                                                                                                                              |
| -------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/index.ts`                   | 组装 Hono 应用、挂中间件与路由、统一 404，并把未处理异常交给全局错误处理器                                                                                        |
| `src/controllers/`               | `health` 与同步接口的薄控制器                                                                                                                                     |
| `src/services/`                  | `streams` / `revs` / `pull` / `push.validators` / `push`，协议语义与数据选择都在这里                                                                              |
| `src/db/schema/`                 | 五张 D1 表的 Drizzle 定义；`src/db/index.ts` 提供 `database()` 与请求级 `getDatabase()`                                                                           |
| `src/middlewares/`、`src/utils/` | 鉴权、日志、请求号、ETag、`jsonBody`；错误类型、`error-handler.ts`、D1 配额分类器 `d1-quota.ts`、token 校验、请求上下文 helper（`getContext/getEnv/getDB/getKV`） |
| `migrations/`、`wrangler.toml`   | D1 迁移与 Worker/D1/KV 绑定配置                                                                                                                                   |
| `test/server.test.ts`            | Vitest 跑在 workerd + Miniflare 中，验证鉴权、校验、分页、冲突、best、回滚、最大批次，以及注入读/写配额错误时的路由信封和多批部分成功后停手                       |
| `src/utils/context.test.ts`      | `context.ts` 的单文件单元测试：验证 `getContext()` 跨 `await` 保持同一请求、并发隔离、`getDB()`/`getKV()` 取到当前绑定，以及请求外无上下文                        |
| `src/utils/d1-quota.test.ts`     | `classifyD1Quota` 的表驱动单元测试：官方读/写原文、cause 链、大小写与负例                                                                                         |

接口字段、错误正文、合并规则和部署步骤只在 [README](../README.md) 维护；客户端状态机与重试/账本见
[本地同步文档](../../videosub/docs/sync.md)。生产配额耗尽只能由官方错误原文/路由注入测试验证，
本地 Miniflare 不证明生产配额文案；配额客户端流程（一次识别、锁内停手、提示与续传）只在本地同步文档说明。
