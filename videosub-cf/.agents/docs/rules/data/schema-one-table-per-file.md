# 表结构一表一文件

**表结构一表一文件**：`src/db/schema/` 下每张表一个文件，`src/db/schema/index.ts` 汇总表定义，`src/db/index.ts` 构造 Drizzle 客户端。改表结构用 `npm run db:generate` 生成 `migrations/`，不手改生成的 SQL；数据迁移用 `drizzle-kit generate --custom` 新建后再写。D1 迁移按 README 执行。
