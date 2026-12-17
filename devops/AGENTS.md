# devops 约束

全局约定见 [`../AGENTS.md`](../AGENTS.md)，本地程序与远端服务的结构规则见各自目录的 `AGENTS.md`。

- **职责**：本目录放仓库级开发与部署辅助工具，不放应用运行时或业务代码。
- **迁移文件命名**：`.ls-lint.yml` 只校验 `videosub/migrations/` 与 `videosub-cf/migrations/`。迁移以四位数字加下划线开头；本地允许 `.sql`、`.py` 和 `AGENTS.md`，远端允许 `.sql` 和 `AGENTS.md`。除配置中的忽略项（远端 `meta/`、本地 `__pycache__` 等）外，不放其他文件或子目录。新增或调整规则时同步修改 `ls-lint.test.mjs`。
- **Wrangler 配置**：`render-wrangler.mjs` 从 `videosub-cf/wrangler.toml` 模板和 `D1_DATABASE_ID`、`KV_NAMESPACE_ID` 生成 gitignored 的 `videosub-cf/wrangler.deploy.toml`。保留模板中的占位符；真实 ID 只由环境变量提供并写入该生成配置，不写进模板、代码、测试、文档或日志。`npm run build -w devops` 只生成配置，根 `deploy:cf` 只委托 Worker 部署；部署与迁移步骤见 [`videosub-cf/README.md`](../videosub-cf/README.md)。
- **测试**：使用 Node 内置 `node --test`，测试文件为 `*.test.mjs`；新增工具要带自测。
- **改完必须验证**：根目录运行 `npm run lint`、`npm test`；改动渲染器时另用临时 ID 运行 `npm run build -w devops`，确认输出后删除生成文件。
