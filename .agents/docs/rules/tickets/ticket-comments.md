# 工单 Comments

评论只由 `ticket.py` 生成并追加到 `## Comments` 末尾，不覆盖或改写历史评论。格式以 [COMMENT 模板](../../../skills/ticket/templates/COMMENT.md)为准；状态流转的固定格式由 `ticket.py status` 生成。

评论头为 `### {来源}@{Agent} {时间}`：单行，`@` 只出现一次，`@` 前是来源、`@` 后是 Agent 名，空格后为时间。例：`### deepseek-flash@DSH 2026-12-22T22:30:00+08:00`、`### manual@manual 2026-12-22T22:30:00+08:00`。

- `--source` 写当前模型的实际名称；不是 AI 的操作写 `manual`。模型名与 Agent 名分开传入，不把 Agent 名混入来源，也不写职责或工具名。
- `--agent` 写当前运行环境标识的 Agent 名：DSH 写 `DSH`，pi agent 写 `Pi`，Codex 写 `Codex`，Claude Code 写 `Claude`；不随会话或子 Agent 名称变化；由调用方每次写入时显式传入，不自动探测、不设默认值，也不写职责或工具名。非 AI 操作 `--source` 与 `--agent` 都写 `manual`。`--agent` 必填，缺失时由 argparse 报错退出，不写入。
- `--source` 与 `--agent` 都必须是单个非空标识符：去首尾空白后不能为空，不能含任何空白字符或 `@`。违反时报错退出，不写入。
- 时间与 Git 基线由脚本从仓库读取。基线为 branch、6 位 commit 与 6 位 tree SHA。
- 创建、新增计划、评论、切换状态、变更目标版本和修订正文都会自动追加评论；新增计划写链接与替代关系，状态流转写原状态、新状态和理由。命令行给出的内容才是事实依据，不编造。
- 历史评论头 `### {来源} {时间}`（无 `@`）保持原样、不回填 Agent 名，仍通过校验；新追加的评论一律使用带 `@Agent` 的格式。校验要求 Comments 中至少有一条带 ISO-8601 时间的标准评论头（新格式或历史格式）并含 `基于 `，正文的普通 `### ` 小标题不算评论头。
