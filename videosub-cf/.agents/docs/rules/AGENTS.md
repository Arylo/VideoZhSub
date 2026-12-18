# videosub-cf 约束索引

本目录按类别分目录，每条约束一个文件。全局约束见[根 rules 索引](../../../../.agents/docs/rules/AGENTS.md)，本地程序规则见 [videosub 约束索引](../../../../videosub/.agents/docs/rules/AGENTS.md)。

## data

- [表结构一表一文件](data/schema-one-table-per-file.md)：schema 按表拆文件；结构变更走生成器，数据迁移用 custom 生成。
- [读写分层](data/db-access-layering.md)：读取、分页、stat、推送写入都用 Drizzle，不拼原生 prepared statements。

## runtime

- [只提供接口](runtime/api-only.md)：`GET /health` 免鉴权，同步接口用 KV 的 `token`；token 只存 KV。
- [缓存边界](runtime/kv-cache-boundary.md)：KV 只存鉴权 token；保留指定中间件与请求内取 DB/KV 的约定。

## deployment

- [部署配置](deployment/deploy-config.md)：真实 D1/KV ID 只来自环境变量，生成 gitignored 的 `wrangler.deploy.toml`。
- [依赖克制](deployment/dependency-minimal.md)：运行时只用 `hono`、`drizzle-orm` 与 ULID 库。

## docs

- [协议只有一份](docs/single-protocol-source.md)：`README.md` 是接口/字段/部署的唯一说明；`videosub/docs/sync.md` 只写客户端流程。
- [文档在本目录](docs/docs-in-subproject.md)：`README.md` 与 `docs/` 留在本目录，不放仓库根的 `docs/`。

## testing

- [测试在本目录](testing/tests-in-subproject.md)：测试放本目录的 `test/` 或源文件旁，不放仓库根的 `tests/`。
- [测试是 Vitest + workerd](testing/vitest-workerd-tests.md)：集成测试放 `test/`，单文件单元测试放源文件隔壁。
- [videosub-cf 改完必须验证](testing/verify-after-change.md)：`npm run lint` 与 `npm test` 干净。
