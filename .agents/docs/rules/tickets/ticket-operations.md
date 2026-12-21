# 工单操作使用 ticket skill

工单写操作统一使用项目 [ticket skill](../../../skills/ticket/SKILL.md) 的单一 CLI `ticket.py`：用 `new`、`plan`、`comment`、`status`、`version`、`revise`；`check`、`list` 只读，`sync` 重建工单列表。目标版本关联的版本里程碑由 [milestone skill](../../../skills/milestone/SKILL.md) 管理。

- 编号、锁定、原子写入、元数据、评论和状态合法性由 CLI 校验；不手写这些生成内容。
- 里程碑进入 `Released` 时由 milestone CLI 把 `Ready to Release` 工单转为 `Done`；已 `Released` 目标不允许新建工单、转入非 `Done` 工单、把 `Done` 退回或移出工单，确需变更先回退里程碑状态。
- 工单写入和里程碑写入（新建、新增计划、状态流转与发布联动）都会自动刷新 `docs/tickets/README.md`，刷新失败时整个写入回滚；列表不手改，规则见[工单列表](ticket-list.md)。
- `ticket.py check` 做工单的结构与一致性校验并接入 CI；发现错误先修复再操作。
- 规则约束判断是否应该做；CLI 只保证已经写下的操作机械一致。执行与发布授权仍按规划规则确认。
