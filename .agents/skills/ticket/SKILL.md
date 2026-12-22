---
name: ticket
description: 在 VideoZhSub 创建或变更工单、计划、评论或状态时使用：通过 ticket CLI 管理工单生命周期并校验。
---

# ticket

工单写操作只通过 `.agents/skills/ticket/scripts/ticket.py`。开始前读取 `.agents/docs/rules/AGENTS.md` 的 `planning` 与 `tickets` 约束；规则决定是否应该做，本 skill 给出操作方式。目标版本依赖的[里程碑](../milestone/SKILL.md)及其当前计划由 milestone skill 管理。

从仓库根目录运行（使用项目的 Python 3.11 环境，需有 `filelock`）。格式以 `templates/TICKET.md`、`templates/PLAN.md`、`templates/COMMENT.md` 为准。不要手写编号、元数据、链接、评论头或状态格式，也不要改写历史评论。

```sh
python .agents/skills/ticket/scripts/ticket.py check
python .agents/skills/ticket/scripts/ticket.py list
python .agents/skills/ticket/scripts/ticket.py sync
```

`check` 只读校验全部工单以及 `docs/tickets/README.md` 工单列表是否与工单一致，有错误时退出码为 1；`list` 输出与列表文件相同的分组列表（工单、状态、目标版本、当前计划与标题）；`sync` 从各工单正文重建工单列表。

`docs/tickets/README.md` 是全量工单列表，内容与 `list` 的输出一致。列表按未发布里程碑、未分类、已发布里程碑的顺序分组，未发布与已发布里程碑各自按版本号升序列出全部里程碑，每个里程碑单独成组（没有工单时组内写 `无。`）。不手改该文件；通过 CLI 创建、计划、评论、状态、版本和修订，或通过 milestone CLI 新建里程碑、新增计划、状态流转，都会自动刷新它；刷新失败时该次写入回滚。

## 新建工单

准备只含五节的正文文件：`## 背景`、`## 目标`、`## 预期范围`（`### 包含`、`### 不包含`）、`## 验收标准`、`## 关联`。可复制 [TICKET 模板](templates/TICKET.md) 从 `## 背景` 到 `## Comments` 之前的部分再填写；验收标准只写大体的结果要求。

```sh
python .agents/skills/ticket/scripts/ticket.py new --title "标题" --body-file ticket-body.md \
  --target-version v0.2.0 --comment "创建依据" --source manual --agent manual
```

- 省略 `--target-version` 即 `未排期`；写了版本则必须已存在且有当前计划的 `docs/milestones/vX.Y.Z/MILESTONE.md`。
- 编号、初始 `ToDo`、当前计划 `无` 与首条评论由 CLI 生成。省略 `--comment` 时写入默认创建评论。
- 不创建空 `plan/`。

## 新增当前计划

准备只含六节的正文文件：`目标与依据`、`详细方案`、`实施步骤`、`详细验收标准`、`风险与恢复方式`、`待确认事项`，可复制 [PLAN 模板](templates/PLAN.md) 的六个 H2 之后填写。

```sh
python .agents/skills/ticket/scripts/ticket.py plan VZS-1 --title "标题" \
  --body-file plan-body.md --source manual --agent manual
```

CLI 分配下一个 `PLAN-N`，填写制定时间、Git 基线、工作区与替代计划，更新「当前计划」，并追加评论。实质修订新增下一号并保留旧计划；不要在旧计划上覆盖改写。

## 评论、状态、版本与正文

```sh
python .agents/skills/ticket/scripts/ticket.py comment VZS-1 --text "补充内容" --source manual --agent manual
python .agents/skills/ticket/scripts/ticket.py status VZS-1 --to "Ready to Dev" --content "流转依据" --source manual --agent manual
python .agents/skills/ticket/scripts/ticket.py version VZS-1 v0.2.0 --content "调整依据" --source manual --agent manual
python .agents/skills/ticket/scripts/ticket.py revise VZS-1 --body-file ticket-body.md --content "修订说明" --source manual --agent manual
```

- `comment` 也接受 `--file 评论文件`。
- 状态只用五个合法值：`ToDo`、`Ready to Dev`、`In-progress`、`Ready to Release`、`Done`。向前只能走一步，可退回任一前态并写明理由；离开 `ToDo` 前必须有当前计划。
- 进入 `Ready to Dev` 前确认计划完整自洽；`Ready to Release` 前确认开发与验证完成；`Done` 前必须有发布记录。CLI 不能代替这些判断或执行、发布授权。
- 开发与验证完成、准备提交时，在提交前运行 `ticket.py status <工单> --to "Ready to Release" --content "<完成与验证说明>" --source … --agent …` 写入状态流转评论，使工单状态、评论与工单列表随当次提交一并入库；合入集成分支时确认这些变更已随分支合入，不单独等用户提醒流转状态。
- 里程碑执行 `milestone.py status … --to Released` 时，该版本的 `Ready to Release` 工单会自动转为 `Done` 并写入发布依据，不需要再手工 `ticket.py status`；有未就绪工单则整个发布被拒绝。已 `Released` 里程碑下，不能新建工单、转入非 `Done` 工单、把 `Done` 退回或移出工单；先回退里程碑状态。
- `version` 的目标为 `vX.Y.Z` 或 `未排期`，目标版本须有已存在且有当前计划的里程碑；新建工单和变更目标版本时，CLI 自动刷新里程碑的 `## 工单` 清单。`revise` 或 `comment` 的正文文件用 `-` 可读标准输入。

## 记录规则

`--source` 与 `--agent` 都必填，分别是评论头 `### {来源}@{Agent} {时间}` 中 `@` 左侧的来源与右侧的 Agent 名：

- `--source`：AI 写当前实际模型名；不是 AI 的操作写 `manual`。不写角色名或工具名，也不要自己缩写或沿用别处旧名字。用 pi agent 跑时模型名取环境变量 `PI_MODEL`（如 `--source "$PI_MODEL"`）。
- `--agent`：写当前运行环境标识的 Agent 名：DSH 写 `DSH`，pi agent 写 `Pi`，Codex 写 `Codex`，Claude Code 写 `Claude`；不随会话或子 Agent 名称变化；由调用方每次写入时显式传入，不自动探测、不设默认值，也不写角色名或工具名。非 AI 操作两者都写 `manual`，评论头为 `### manual@manual {时间}`。
- 两个参数都必须是单个非空标识符：去首尾空白后不能为空，不能含空白字符或 `@`。`--agent` 缺失时由 argparse 报错并以退出码 2 结束，不写入；参数值非法时报错退出，也不写入。
- 历史评论头 `### {来源} {时间}` 保持原样、不回填 Agent 名，仍通过 `check`；新追加的评论一律使用带 `@Agent` 的格式。

CLI 自动记录带时区的当前时间与 `branch@commit（tree SHA）`，commit 与 tree SHA 均取 6 位，并把这些信息随评论追加。无法取得信息或校验失败时不要手写伪造，先处理原因。

创建、计划、评论、状态、版本和修订都会留下评论；需要说明的裁决、验证结论和变化依据放入 `--content`、`--comment` 或正文，不编造事实。完成后运行 `check`；不要手工修复格式而绕过校验。
