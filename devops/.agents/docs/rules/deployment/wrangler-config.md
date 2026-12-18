# Wrangler 配置

**Wrangler 配置**：`render-wrangler.mjs` 从 `videosub-cf/wrangler.toml` 模板和 `D1_DATABASE_ID`、`KV_NAMESPACE_ID` 生成 gitignored 的 `videosub-cf/wrangler.deploy.toml`。保留模板中的占位符；真实 ID 只由环境变量提供并写入该生成配置，不写进模板、代码、测试、文档或日志。`npm run build -w devops` 只生成配置，根 `deploy:cf` 只委托 Worker 部署；部署与迁移步骤见 [`videosub-cf/README.md`](../../../../../videosub-cf/README.md)。
