# 计划文档

工单计划位于 `docs/tickets/VZS-N/plan/PLAN-N.md`，由 `ticket.py plan` 创建；里程碑计划位于 `docs/milestones/vX.Y.Z/plan/PLAN-N.md`，由 `milestone.py plan` 创建。每个工单和里程碑各自从 `PLAN-1` 起连续编号，不补零；未制定计划时不创建 `plan/`。格式以 [PLAN 模板](../../../skills/ticket/templates/PLAN.md) 为准。

- 制定时间、Git 基线与工作区由脚本按实际状态写入：时间为含时区 ISO 8601；基线包含 branch、6 位 commit、6 位 tree SHA；未提交修改只记为 dirty 项数，不属于 HEAD tree。
- 工单计划细化实现、验收场景与验证方式；`TICKET.md` 只写大体要求。里程碑计划记录版本范围、依赖、顺序与发布验收。
- 实质更新新增下一号，并在「替代计划」链接上一份；旧计划保留。脚本同时把所属工单或里程碑的「当前计划」指向新文件并追加评论，写明变化与依据。已 `Released` 的里程碑不能新增计划，先回退状态。
- 版本状态与包含工单见[里程碑](../milestones/milestone-documents.md)。工单用「目标版本」链接已有当前计划的里程碑；未定写 `未排期`。里程碑计划变化影响工单时，同步修改相关工单并留下评论。
