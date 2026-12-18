# 提交信息（commit message）

> [← 返回 README](../../README.md) · [目录结构与开发](dev.md) · [约束索引](rules/AGENTS.md)

提交信息的写法约束见[约束索引](rules/AGENTS.md)。

## 格式

```text
<type>(<scope>): <description>

<body>

[BREAKING CHANGE: <说明>]
```

## type

| type | 用在哪 |
|---|---|
| `feat` | 新功能 / 新模型 / 新管线 |
| `fix` | 修 bug |
| `refactor` | 不改行为的重构 |
| `perf` | 只改性能 |
| `docs` | 只改文档 |
| `build` | 依赖、打包、wheel、venv |
| `chore` | 其它杂活（清理死代码、删无用 import 也算这里） |
| `revert` | 回退 |

## scope

按改动归属选择，不按内部层名细分：

| scope | 覆盖范围 |
|---|---|
| `videosub` | 本地程序，含 CLI、模型、管线、数据库、迁移及测试 |
| `videosub-cf` | 云端服务，含接口、数据库、迁移、部署配置及测试 |
| `devops` | 仓库级开发、检查与部署辅助工具 |
| `agents` | 全仓通用协作规则与协作说明，含各级 `.agents/`、`AGENTS.md`；不含工单、里程碑体系 |
| `tickets` | 工单及其计划、评论与状态，及对应的规则、skill、CLI 与校验 |
| `milestones` | 里程碑、版本计划与发布联动，及对应的规则、skill、CLI 与校验 |
| `repo` | 仓库公共事务，含 CI、根级工具配置、跨项目总览与发布记录 |

- **type 表示改什么，scope 表示归谁**。文档修改用 `docs` type，不另设 `docs` scope。
- 子项目自己的文档、测试、依赖随所属项目；通用协作规则归 `agents`，工单归 `tickets`，里程碑归 `milestones`。
- 跨项目但属于一个完整改动时，省略 scope；无关改动分开提交。`repo` 不作跨项目兜底。
- 内部层名写进描述，不再作为 scope。

## 提交前

- [提交前跑验证](rules/commit/commit-validation.md)
- [提交前只读检查文件范围](rules/commit/commit-scope-check.md)
- [commit message 必须先二次确认](rules/git/git-commit-message-confirm.md)
- [git add 默认禁止](rules/git/git-add-forbidden.md)
- [git commit 确认后直接执行](rules/git/git-commit-after-confirm.md)

## 例子

```text
feat(videosub): 本地离线把视频/文件夹转成中文字幕

- 识别：Silero VAD → Qwen3-ASR → ForcedAligner 校时；长音频按静音点切块
- 翻译：NLLB + 各 GGUF 引擎、翻译记忆库复用、CometKiwi 打分择优
- 字幕：断行 + 时间轴修正输出 .zh.srt，按需烧字幕成片
```

```text
fix(videosub): 缺 best 的行在补分后仍然补不上

- refresh_best 原来只发 UPDATE，没有 best 行时影响 0 行
- 改成 INSERT … ON CONFLICT DO UPDATE，与 save_best 保持一致
```

```text
refactor(videosub): 两个 SQLite 库合并成 cache/zhsub.db

- line/tr/best/model 四张表同库，DDL 合并为 SCHEMA
- 数据格式版本改用 PRAGMA user_version（VERSION=2）
```
