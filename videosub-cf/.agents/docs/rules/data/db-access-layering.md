# 读写分层

**读写分层**：读取、按 rev 分页、stat、推送写入都用 Drizzle（`src/services/{pull,revs,push}.ts`）。`src/services/push.ts` 用 `insert`、`onConflictDoUpdate` 和 `sql` 片段表达条件写入，把 best 重算与 rev 元数据放进同一个 Drizzle `db.batch()`；不直接拼原生 prepared statements。业务行字段用 snake_case，接口顶层字段用 camelCase（如 `localRev`、`modelId`）；返回行不带 `rev`。
