# devops 约束索引

本目录按类别分目录，每条约束一个文件。全局约束见[根 rules 索引](../../../../.agents/docs/rules/AGENTS.md)。

## responsibility

- [职责](responsibility/responsibility.md)：只放仓库级开发与部署辅助工具，不放应用运行时或业务代码。

## migrations

- [迁移文件命名](migrations/migration-file-naming.md)：目录限制见各迁移目录的约束；调整时同步 lint 配置与测试。

## deployment

- [Wrangler 配置](deployment/wrangler-config.md)：从模板与环境变量生成 gitignored 配置，真实 ID 不进仓库。

## testing

- [测试用 node --test](testing/node-test.md)：测试文件为 `*.test.mjs`，新增工具要带自测。
- [devops 改完必须验证](testing/verify-after-change.md)：根目录 `npm run lint`、`npm test`；改渲染器时临时生成并删除配置。
