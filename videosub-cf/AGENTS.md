# videosub-cf 约束

全局协作规范见 [`../AGENTS.md`](../AGENTS.md)，`videosub` 的结构规则见 [`../videosub/AGENTS.md`](../videosub/AGENTS.md)。

- **表结构一表一文件**：`src/db/schema/{line,tr,best,model,rev}.ts`，`src/db/index.ts` 组装 Drizzle。
  改结构 → `npm run db:generate` 生成 `migrations/`，不要手改生成的 SQL；数据迁移用
  `drizzle-kit generate --custom` 新建后再写。`migrations/0000_sync_schema.sql` 生成最终结构：
  `model` 以 26 位 ULID `id` 为主键、`name` 唯一；`migrations/0001_seed_models.sql` 写入 23 个
  模型及初始 `model` rev。远端 D1 迁移先按 README 生成 `wrangler.deploy.toml`，再用
  `npx wrangler d1 migrations apply videosub --remote -c wrangler.deploy.toml`；本地用 `--local`。
- **部署配置**：`wrangler.toml` 是模板，真实 D1/KV ID 只来自环境变量；`npm run build -w devops` 生成
  gitignored 的 `wrangler.deploy.toml`，部署和远端 D1 迁移都使用它。
- **读写分层**：读取、按 rev 分页、stat、推送写入都用 Drizzle（`src/services/{pull,revs,push}.ts`）。
  `src/services/push.ts` 用 `insert`、`onConflictDoUpdate` 和 `sql` 片段表达条件写入，把 best 重算与
  rev 元数据放进同一个 Drizzle `db.batch()`；不直接拼原生 prepared statements。
  wire 字段是 snake_case，返回行不带 `rev`。
- **协议只有一份**：`README.md` 是接口/字段/部署的唯一说明；`videosub/docs/sync.md` 只写客户端流程。
  没有 `/check`、时间窗口或分片；`rev` 表只存编号元数据，不保存历史行内容。
- **测试是 Vitest + workerd**：`npm test`；测试文件一律用 `.test.ts` 后缀。跨文件或走 Worker HTTP 壳的集成测试写 `test/*.test.ts`，用 `SELF.fetch` + `env.DB` 核对。
  **只测单个源文件的单元测试放在该源文件隔壁，命名 `<同名>.test.ts`**（如 `src/utils/context.test.ts`），不放进 `test/`。
- **只提供接口**：Hono + Workers；`GET /health` 免鉴权，`POST /sync/stat|pull|push` 用 KV 的 `token`。
  表在 D1、token 只在 KV；不写进代码、配置、日志或 README 示例。
- **缓存边界**：KV 只存鉴权 token；不缓存业务数据。保留 Hono 的 `context-storage`、`bearer-auth`、`request-id`、`logger`、
  `etag` 中间件；`context-storage` 必须最先注册。业务函数不接收 `c`/`db`/`binding` 参数：在请求内直接用
  `src/utils/context.ts` 的 `getDB()` / `getKV()`（鉴权也读 KV），Drizzle 用 `src/db/index.ts` 的 `getDatabase()`；
  etag 只对 GET/HEAD 生效，目前只作用于 `/health`。
- **依赖克制**：运行时用 `hono`、`drizzle-orm` 和 ULID 库，其余都是开发依赖。
- **文档与测试在本目录**：`README.md` / `test/` / 源文件旁的 `*.test.ts`，不要放仓库根的 `docs/`、`tests/`。
- **改完必须验证**：`npm run lint`（oxfmt、oxlint、tsc）与 `npm test` 干净。
