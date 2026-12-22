---
name: milestone
description: 在 VideoZhSub 建立、切换或修正版本里程碑时使用：通过 milestone CLI 管理版本状态、发布依据和工单清单。
---

# milestone

里程碑写操作只通过 `.agents/skills/milestone/scripts/milestone.py`。开始前读取 `.agents/docs/rules/AGENTS.md` 的 `planning` 与 `milestones` 约束；规则决定是否应该做，本 skill 给出操作方式。

从仓库根目录运行（使用项目的 Python 3.11 环境，需有 `filelock`）。格式以 [MILESTONE 模板](templates/MILESTONE.md) 和 [PLAN 模板](../ticket/templates/PLAN.md) 为准。不要手写状态、当前计划链接、工单清单或 Comments。

```sh
python .agents/skills/milestone/scripts/milestone.py check
python .agents/skills/milestone/scripts/milestone.py list
```

`check` 只读校验全部里程碑，有错误时退出码为 1；`list` 输出里程碑、状态、当前计划与工单数。

## 建立与状态

```sh
python .agents/skills/milestone/scripts/milestone.py new v0.3.0 --content "建立依据" --source manual --agent manual
python .agents/skills/milestone/scripts/milestone.py status v0.3.0 --to In-progress --content "依据" --source manual --agent manual
```

- `new` 初始状态为 `ToDo`、当前计划 `无`，不要求先有计划；目录或记录已存在时报错。
- `new`、`plan` 与状态流转会同时刷新 `docs/tickets/README.md` 的里程碑分组与工单行；刷新失败时本次写入回滚。
- 状态只用 `ToDo`、`In-progress`、`Released`，向前只能一步，可退任一前态；必须写明 `--content`。进入非 `ToDo` 状态前必须有当前计划；进入 `Released` 前确认当前计划的发布条件已满足并把依据写入 `--content`。
- 未发布的里程碑在 `docs/milestones/vX.Y.Z/CHANGELOG.md` 维护本版更新日志：每当一个工单完成（进入 `Ready to Release`）后，把该工单带来的用户可见变化写入该文件，文件尚不存在时先创建；这是里程碑文档维护，不写入根目录 `CHANGELOG.md`，也不在工单评论中记录。
- 进入 `Released` 前把该里程碑目录内的 `CHANGELOG.md` 定稿；发布时把定稿内容写入根目录 `CHANGELOG.md` 顶部对应版本的条目（`## [vX.Y.Z] - 发布日期`），并删除里程碑目录下的 `CHANGELOG.md`。根目录已发布版本条目进入后不再修改，回退里程碑也不恢复修改权。
- `--to Released` 要求该版本所有工单为 `Ready to Release` 或 `Done`。CLI 把 `Ready to Release` 逐个转为 `Done`、写入发布依据与状态评论，再写入里程碑；`Done` 不动；有未就绪工单时拒绝且不写入任何文件。
- 已 `Released` 里程碑的工单必须全部 `Done`（`check` 校验）。之后不能新建工单或转入非 `Done` 工单，不能把 `Done` 退回或移出工单；确需调整先回退里程碑状态。回退不会自动回退工单。
- `--source` 与 `--agent` 都必填，评论头为 `### {来源}@{Agent} {时间}`：`--source` 写当前实际模型名（不是 AI 的操作写 `manual`，不写角色名或工具名，也不要自己缩写或沿用别处旧名字；用 pi agent 跑时模型名取环境变量 `PI_MODEL`，如 `--source "$PI_MODEL"`）；`--agent` 写当前运行环境标识的 Agent 名（DSH 写 `DSH`，pi agent 写 `Pi`，Codex 写 `Codex`，Claude Code 写 `Claude`；不随会话或子 Agent 名称变化；不自动探测、不设默认值，也不写角色名或工具名）。非 AI 操作两者都写 `manual`，评论头为 `### manual@manual {时间}`。
- 这两个参数都必须是单个非空标识符：去首尾空白后不能为空，不能含空白字符或 `@`。`--agent` 缺失时由 argparse 报错并以退出码 2 结束，不写入；参数值非法时报错退出，也不写入。
- 里程碑评论、发布联动写入工单的 Done 评论与工单 Comments 使用同一格式；历史评论头 `### {来源} {时间}` 保持原样、不回填 Agent 名，仍通过 `check`。

## 新增当前计划

准备只含六节的正文文件：`目标与依据`、`详细方案`、`实施步骤`、`详细验收标准`、`风险与恢复方式`、`待确认事项`，可复制 [PLAN 模板](../ticket/templates/PLAN.md) 的六个 H2 之后填写。

```sh
python .agents/skills/milestone/scripts/milestone.py plan v0.3.0 --title "标题" \
  --body-file plan-body.md --source manual --agent manual
```

CLI 分配下一个 `PLAN-N`，填写制定时间、Git 基线、工作区与替代计划，更新「当前计划」并追加评论。实质修订新增下一号并保留旧计划；不要覆盖改写旧计划。`--body-file -` 可从标准输入读取。已 `Released` 的里程碑不能新增计划，先回退状态。

## 工单清单

`## 工单` 只列目标版本为该版本的全部工单，由 CLI 从工单「目标版本」派生，不在里程碑重复工单状态、范围、验收或进展。

```sh
python .agents/skills/milestone/scripts/milestone.py sync v0.3.0
```

新建工单或变更目标版本时由 ticket CLI 自动维护；不要手改清单。漂移时用 `sync [vX.Y.Z]` 重建，省略版本处理全部。

## 记录规则

CLI 自动记录带时区的当前时间与 `branch@commit（tree SHA）`，commit 与 tree SHA 均取 6 位，并把这些信息随 Comments 追加。无法取得信息或校验失败时不要手写伪造，先处理原因。

建立里程碑、新增计划和状态流转都会追加 Comments；需要说明的裁决、验证结论和变化依据放入 `--content`，不编造事实。完成后运行 `check`；不要手工修复格式而绕过校验。
