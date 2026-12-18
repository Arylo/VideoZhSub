# 工单正文

- [TICKET 模板](../../../skills/ticket/templates/TICKET.md)是格式的唯一来源；标题、元数据与章节名称和顺序不得改动。正文用 `ticket.py revise` 修订，不手改生成的元数据或评论。
- 正文只记当前事实；历史变化通过 Comments 追加，不改写历史评论。
- 状态取[五态](ticket-status.md)之一；目标版本为 `未排期` 或链接对应里程碑 `../../milestones/vX.Y.Z/MILESTONE.md`，用 `ticket.py version` 变更。目标版本必须有已建立且有当前计划的[里程碑](../milestones/milestone-documents.md)。
- 当前计划只链接最新一份有效计划，尚未制定时写 `无`；里程碑计划的约束见[计划文档](../planning/plan-documents.md)。
- 验收标准只写大体、结果层面的要求；具体场景、边界条件、验证步骤与通过标准写进计划。
- 评论的格式与记录要求见[工单 Comments](ticket-comments.md)。
