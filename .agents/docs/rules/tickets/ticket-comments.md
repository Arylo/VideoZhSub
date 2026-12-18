# 工单 Comments

评论只由 `ticket.py` 生成并追加到 `## Comments` 末尾，不覆盖或改写历史评论。格式以 [COMMENT 模板](../../../skills/ticket/templates/COMMENT.md)为准；状态流转的固定格式由 `ticket.py status` 生成。

- `--source` 写当前模型的实际名称；不是 AI 的操作写 `manual`。不写 Agent 角色或工具名。
- 时间与 Git 基线由脚本从仓库读取。基线为 branch、6 位 commit 与 6 位 tree SHA。
- 创建、新增计划、评论、切换状态、变更目标版本和修订正文都会自动追加评论；新增计划写链接与替代关系，状态流转写原状态、新状态和理由。命令行给出的内容才是事实依据，不编造。
