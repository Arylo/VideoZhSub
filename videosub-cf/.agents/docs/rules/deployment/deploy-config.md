# 部署配置

**部署配置**：`wrangler.toml` 是模板，真实 D1/KV ID 只来自环境变量；`npm run build -w devops` 生成 gitignored 的 `wrangler.deploy.toml`，部署和远端 D1 迁移都使用它。
