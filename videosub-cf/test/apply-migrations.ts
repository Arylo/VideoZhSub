import { applyD1Migrations, env } from "cloudflare:test";

// 每个测试文件在同一个 workerd 里跑，迁移只需灌一次。
await applyD1Migrations(env.DB, env.TEST_MIGRATIONS);
