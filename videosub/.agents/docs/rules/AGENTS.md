# videosub 约束索引

本目录按类别分目录，每条约束一个文件。仓库全局约束见[根 rules 索引](../../../../.agents/docs/rules/AGENTS.md)。

## architecture

- [入口脚本集中在 cli/](architecture/cli-entry-scripts.md)：`cli/` 的入口与参数成对定义，`add_argument` 不回脚本本体；`modelhub` 的模块 CLI 例外。
- [分层职责与依赖边界](architecture/layering.md)：`utils/` → `services/` → `modelhub/` → `pipelines/`；实际依赖边界见规则正文。
- [新功能按层放置](architecture/feature-layer-placement.md)：模型行为进 `modelhub/adapters/`，编排进 `pipelines/`，纯逻辑进 `utils/`。

## configuration

- [没有配置层](configuration/no-config-layer.md)：不新增 `config/` 或读配置文件；模型参数写适配器 json，本机差异只进 `.env`。
- [环境变量只有一个入口](configuration/env-single-entry.md)：统一经 `videosub/utils/env.py`，不裸读 `os.environ`。

## models

- [不指定具体模型文件](models/no-explicit-model-files.md)：不设 `ZHSUB_MODEL_*` 口子，文件按适配器 `pattern` 命名。
- [加引擎的方式](models/add-engine.md)：在 `modelhub/adapters/` 放一对 `.json` + `.py`，再跑 `db sync`。
- [缓存指纹随配置变化失效](models/cache-fingerprint.md)：引擎选择、prompt/options、融合策略变化会让旧缓存失效。

## data

- [落库持久化的放置](data/persistence-placement.md)：落库内容进 `services/` + `videosub/migrations/`；`db/` 只放连接、`Store` 与迁移执行器。
- [表结构与数据迁移规则](data/schema-migrations.md)：表结构只写 `migrations/*.sql`，数据迁移写 `*.py`，引用模型只存 `model_id`。
- [主管线启动先跑迁移门禁](data/startup-migration-gate.md)：迁移未跑全或账本不一致就退出。

## docs

- [不落历史上下文](docs/no-local-history.md)：代码与文档不写外部项目名、本机机器型号或本地路径清单。

## verification

- [videosub 改完必须验证](verification/verify-after-change.md)：运行测试、`--help`、`--print-models`、`db list` 与缓存指纹检查，并贴结果。
