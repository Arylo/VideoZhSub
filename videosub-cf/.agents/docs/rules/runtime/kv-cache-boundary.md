# 缓存边界

**缓存边界**：KV 只存鉴权 token，不缓存业务数据。保留 Hono 的 `context-storage`、`bearer-auth`、`request-id`、`logger`、`etag` 中间件；`context-storage` 必须最先注册。业务函数不接收 `c`/`db`/`binding` 参数：在请求内直接用 `src/utils/context.ts` 的 `getDB()` / `getKV()`（鉴权也读 KV），Drizzle 用 `src/db/index.ts` 的 `getDatabase()`；etag 只对 GET/HEAD 生效，目前只作用于 `/health`。
