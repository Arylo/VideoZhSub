# 里程碑

版本里程碑位于 `docs/milestones/vX.Y.Z/MILESTONE.md`，一版一份。操作使用 [milestone skill](../../../skills/milestone/SKILL.md) 的 CLI `milestone.py`，格式以 [MILESTONE 模板](../../../skills/milestone/templates/MILESTONE.md) 为准。版本范围、顺序与发布验收以该里程碑的当前计划为唯一来源；两者互不替代。

- 状态固定为 `ToDo`、`In-progress`、`Released`，按此顺序。用 `milestone.py status` 流转（写入时显式传入 `--source` 与 `--agent`）：拒绝原地不动与向前跳级，可退回任一前态并写明理由。进入 `Released` 前确认版本计划的发布条件已满足，并把发布依据写入 `--content`；状态不代替执行或发布授权。
- 进入 `Released` 时，CLI 把该版本的 `Ready to Release` 工单逐个转为 `Done` 并追加发布联动评论，已 `Done` 的不动；任一工单未到 `Ready to Release` 就拒绝发布且不写入文件。`Released` 里程碑的工单必须全为 `Done`，由 `milestone.py check` 校验；回退里程碑不自动回退工单。
- 已 `Released` 的里程碑受 CLI 保护：不能新建工单或转入非 `Done` 工单，不能移出工单，也不能把 `Done` 退回。确需调整先回退里程碑状态。
- 用 `milestone.py new vX.Y.Z --source … --agent …` 建立里程碑，初始状态 `ToDo`、当前计划 `无`；新建不要求已有计划。`milestone.py list` 只读列出状态、当前计划与工单数。
- 进入非 `ToDo` 状态前须有当前计划。用 `milestone.py plan vX.Y.Z --title … --body-file … --source … --agent …` 从 `PLAN-1` 起连续编号，保留旧版并在新计划写明替代关系；CLI 更新当前计划并追加 Comments。已 `Released` 不能新增计划，先回退状态。
- 里程碑下每完成一个工单（进入 `Ready to Release`）后，按[更新日志规则](changelog.md)更新该里程碑目录内的 `CHANGELOG.md`；这是里程碑文档维护，不在工单评论中记录，未发布前也不写根目录 `CHANGELOG.md`，发布时才把定稿写入根目录并冻结。
- `## 工单` 只列目标版本为该版本的全部工单，按工单编号链接各自的 `TICKET.md`；它由 CLI 从工单「目标版本」派生，不在里程碑重复工单状态、范围、验收或进展。新建工单或变更目标版本时自动维护，不手写；漂移时用 `milestone.py sync [vX.Y.Z]` 重建。
- 里程碑新建、新增计划和状态流转会同时刷新 `docs/tickets/README.md` 工单列表；刷新失败时回滚本次写入。
- `docs/milestones/` 只放 `AGENTS.md` 与 `vX.Y.Z/` 目录；每个版本目录放 `MILESTONE.md`，未发布的版本另放 `CHANGELOG.md`（发布时移入根目录 `CHANGELOG.md` 后删除），有计划的版本另放 `plan/PLAN-N.md`，未制定计划时不创建 `plan/`。不再使用 `docs/plan/` 或版本目录顶层的 `PLAN.md`。里程碑 Comments、发布联动写入工单的 Done 评论与工单 Comments 使用同一评论头 `### {来源}@{Agent} {时间}`，来源、Agent、时间与 Git 基线沿用[工单 Comments](../tickets/ticket-comments.md) 的规则；`--agent` 必填，历史评论保持原样，Comments 只追加，不改写历史。
- `milestone.py check` 校验里程碑并接入 CI；工单自身的校验由 [ticket skill](../../../skills/ticket/SKILL.md) 负责。
