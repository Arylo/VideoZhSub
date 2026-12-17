import { defineConfig } from "drizzle-kit";

// 只用来生成 migrations/ 里的 SQL；D1 那边仍旧用 `wrangler d1 migrations apply` 执行。
export default defineConfig({
  dialect: "sqlite",
  schema: "./src/db/schema/*.ts",
  out: "./migrations",
});
