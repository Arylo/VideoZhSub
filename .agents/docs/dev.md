# 目录结构与开发

> [← 返回 README](../../README.md)

## 代码结构

入口是 `cli/zhsub.py`（`zhsub.py` 只是转发壳）；命令行参数在同名 `.args.py`。
上层依赖下层，**不反向**；各层的改动规则见该目录的 `AGENTS.md` 或所属子项目的 `.agents/docs/rules/AGENTS.md`。这里只列职责，不手抄会漂移的文件清单。

| 目录 | 职责 | 修改规则 |
|---|---|---|
| `cli/` | 所有命令行脚本及参数定义 | [videosub 规则索引](../../videosub/.agents/docs/rules/AGENTS.md) |
| `videosub/utils/` | 纯逻辑：环境变量入口、日志、文本、音频 | [utils/AGENTS.md](../../videosub/utils/AGENTS.md) |
| `videosub/services/` | 第三方程序、数据库、落盘；翻译记忆库和模型表读写 | [services/AGENTS.md](../../videosub/services/AGENTS.md) |
| `videosub/modelhub/` | 模型清单、声明身份（ULID）、路径解析、下载、静态参数和缓存指纹 | [modelhub/AGENTS.md](../../videosub/modelhub/AGENTS.md) |
| `videosub/pipelines/` | 流程编排：选引擎、识别 → 清洗 → 翻译 → 择优 → 输出、子进程与同步时机 | [pipelines/AGENTS.md](../../videosub/pipelines/AGENTS.md) |
| `videosub/db/` | SQLite 连接、`Store`、迁移执行器 | [db/AGENTS.md](../../videosub/db/AGENTS.md) |
| `videosub/migrations/` | SQLite 表结构和数据迁移，只追加 | 见 [数据库结构](../../videosub/docs/database.md)、[升级与恢复](../../videosub/docs/upgrade.md) |
| `videosub/tests/` | Python 测试，平铺的 `test_*.py` | [videosub 规则索引](../../videosub/.agents/docs/rules/AGENTS.md) |
| `videosub/docs/` | 本地程序文档，索引见 README 的“文档” | — |

`cli/` 的具体文件和 `videosub/` 各层里的模块直接看目录；模型行为写在 `videosub/modelhub/adapters/` 的成对 `<slug>.json` + `<slug>.py` 里。`videosub` 的入口、分层、环境变量和验证约束见 [videosub 规则索引](../../videosub/.agents/docs/rules/AGENTS.md)。

仓库根目录：

```
zhsub.py            兼容入口（runpy → cli/zhsub.py）
cli/                所有命令行脚本与参数
videosub/           真正的代码（见上）
.agents/docs/       全局协作文档：rules/ 下每条约束一个文件，另有提交信息与目录结构说明
docs/               全局项目总览（总架构、总流程图、工单与里程碑）
docs/tickets/       工单正文与当前计划（ticket CLI 管理）
docs/milestones/    版本里程碑、编号计划与由目标版本派生的工单清单（milestone CLI 管理）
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

`videosub` 的改动约定按条拆在 [videosub 规则索引](../../videosub/.agents/docs/rules/AGENTS.md)（功能放置、加引擎、落库、迁移、缓存指纹）。

## 运行期数据

根目录由 `.env` 的 `ZHSUB_HOME` 决定（默认值见 [配置](../../videosub/docs/config.md)）：

- 中间结果 / 缓存：`<ZHSUB_HOME>\work\<文件名>-<哈希>\`
- 数据库：`<ZHSUB_HOME>\cache\zhsub.db`（一个库里八张当前表：
  翻译记忆库 `line` / `tr` / `tr_sec` / `best` + 模型表 `model` / `model_file`，
  外加同步编号账本 `rev` 与迁移账本 `migrations`；表结构见 `videosub/migrations/*.sql`
  和 [结构图](../../videosub/docs/database.md)，刷新模型表用 `python -m videosub.modelhub db sync`）
- 模型：`<ZHSUB_HOME>\models\`（下载/转换的中间件在 `models\build\`）

提交代码前先看 [提交信息](commit.md) 的格式与 type / scope。
