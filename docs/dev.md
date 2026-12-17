# 目录结构与开发

> [← 返回 README](../README.md)

## 代码结构

入口是 `cli/zhsub.py`（`zhsub.py` 只是转发壳）；命令行参数在同名 `.args.py`。
上层依赖下层，**不反向**；每层的改动规则写在该目录的 `AGENTS.md`。这里只列职责，不手抄会漂移的文件清单。

| 目录 | 职责 | 修改规则 |
|---|---|---|
| `cli/` | 所有命令行脚本及参数定义 | [videosub/AGENTS.md](../videosub/AGENTS.md) |
| `videosub/utils/` | 纯逻辑：环境变量入口、日志、文本、音频 | [utils/AGENTS.md](../videosub/utils/AGENTS.md) |
| `videosub/services/` | 第三方程序、数据库、落盘；翻译记忆库和模型表读写 | [services/AGENTS.md](../videosub/services/AGENTS.md) |
| `videosub/modelhub/` | 模型清单、声明身份（ULID）、路径解析、下载、静态参数和缓存指纹 | [modelhub/AGENTS.md](../videosub/modelhub/AGENTS.md) |
| `videosub/pipelines/` | 流程编排：选引擎、识别 → 清洗 → 翻译 → 择优 → 输出、子进程与同步时机 | [pipelines/AGENTS.md](../videosub/pipelines/AGENTS.md) |
| `videosub/db/` | SQLite 连接、`Store`、迁移执行器 | [db/AGENTS.md](../videosub/db/AGENTS.md) |
| `videosub/migrations/` | SQLite 表结构和数据迁移，只追加 | 见 [数据库结构](../videosub/docs/database.md)、[升级与恢复](../videosub/docs/upgrade.md) |
| `videosub/tests/` | Python 测试，平铺的 `test_*.py` | [videosub/AGENTS.md](../videosub/AGENTS.md) |
| `videosub/docs/` | 本地程序文档，索引见 README 的“文档” | — |

`cli/` 的具体文件和 `videosub/` 各层里的模块直接看目录；模型行为写在 `videosub/modelhub/adapters/` 的成对 `<slug>.json` + `<slug>.py` 里。`videosub/AGENTS.md` 是入口、分层、环境变量和验证的总约定。

仓库根目录：

```
zhsub.py            兼容入口（runpy → cli/zhsub.py）
cli/                所有命令行脚本与参数
videosub/           真正的代码（见上）
docs/               全局约定与总览（提交信息、目录结构、总架构与总流程图）
videosub/docs/      videosub 程序与平台相关文档（配置 / 模型 / 流水线 / 用法 / 结构图…）
videosub/tests/     videosub 的 Python 测试（平铺的 test_*.py）
videosub-cf/        远端同步服务（Hono + Workers，D1 存表、KV 存 token，仅接口无页面）
videosub-cf/docs/   云端服务的架构与数据库结构图
.env.example        .env 模板（复制成 .env 再改，.env 不进 git）
requirements.txt    venv 依赖
.venv\              独立 Python 环境
```

**没有配置层**：引擎来自模型表，每个模型的 prompt/options 在自己的 `adapters/*.json`，
本机差异只在 `.env`。`videosub/utils/env.py` 的 `SPEC` 是环境变量的唯一来源，
`cli/gen_env_example.py` 由它生成 `.env.example`（`--check` 校验是否漂移）。

`cli/*.py` 都可以从任意目录直接跑（脚本里自己把仓库根插进 `sys.path`），例如
`python cli/check_engines.py --engines hy_mt`。

## 改动约定

- 新功能先想清楚放哪一层（各目录的完整规则见该目录的 `AGENTS.md`）：
  - 某个模型的加载 / prompt / 回复解析 / 推理 / 打分 → `modelhub/adapters/*`
  - 第三方程序 / DB / 落盘 → `services/`
  - 流程顺序、打分时机、择优 / 复译 → `pipelines/`
  - 纯逻辑（文本、切块、格式化）→ `utils/`
- 加引擎 = 在 `modelhub/adapters/` 放一对 `.json` + `.py`（`roles` 决定它参与哪些环节，
  `options`/`prompt`/`aliases`/`status` 都写在 json 里），然后 `python -m videosub.modelhub db sync`；
  **没有引擎清单文件**，模型表扫出来就是清单
- 没有配置层：行为用代码默认值，模型相关写在 `adapters/*.json`，本机差异只进 `.env`
  （变量名与默认值只在 `videosub/utils/env.py` 的 `SPEC`，`cli/gen_env_example.py` 生成模板）
- 要落库的东西进 `services/`（`memory.py` / `models_db.py`）+ `videosub/migrations/`：
  翻译记忆、模型清单的本机状态；`db/` 只放连接、`Store` 与迁移执行器（`migrate.py`）
- 表结构只写在 `videosub/migrations/*.sql`；需要判断（表/列在不在）或要搬数据、换算的步骤写成 `*.py`
  （模块里一个 `up(conn, log)`）：按序号跑、每个文件一个事务、跑过的记进 `migrations` 表
  （只追加，不改已跑过的 SQL）；引用模型一律存 `model_id`（适配器 json 里的 26 位 ULID `id`），不存文件名
- 主管线（标准 / `--fast`）下去就先跑迁移并核对账本，没跑全、内容变了、文件缺了都直接退出；
  `cli/migrate.py` 是同一个入口的手动版（`--status` / `--check` 只读，不建库）
- 缓存指纹在 `modelhub/fingerprint.py`：改了引擎选择、适配器的 prompt/options、融合策略
  都会让旧缓存失效（这是预期行为）

## 运行期数据

根目录由 `.env` 的 `ZHSUB_HOME` 决定（默认值见 [配置](../videosub/docs/config.md)）：

- 中间结果 / 缓存：`<ZHSUB_HOME>\work\<文件名>-<哈希>\`
- 数据库：`<ZHSUB_HOME>\cache\zhsub.db`（一个库里八张当前表：
  翻译记忆库 `line` / `tr` / `tr_sec` / `best` + 模型表 `model` / `model_file`，
  外加同步编号账本 `rev` 与迁移账本 `migrations`；表结构见 `videosub/migrations/*.sql`
  和 [结构图](../videosub/docs/database.md)，刷新模型表用 `python -m videosub.modelhub db sync`）
- 模型：`<ZHSUB_HOME>\models\`（下载/转换的中间件在 `models\build\`）

提交代码前先看 [提交信息](commit.md) 的格式与 type / scope。
