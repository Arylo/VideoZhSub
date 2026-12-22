# PLAN-3 评论头改为 来源@Agent

- 制定时间：2026-12-22T22:31:17+08:00
- Git 基线：intergration/v0.2.0@0cef31（tree 51f8f5）
- 工作区：未提交修改 4 项（HEAD tree 不包含）
- 替代计划：[PLAN-2](PLAN-2.md)

## 目标与依据

依据 VZS-23 工单要求、v0.2.0 里程碑计划 PLAN-1（VZS-23 行：ticket 与 milestone CLI 增加必填 `--agent`，评论头记录 Agent 名与模型名），以及用户对格式的最终要求：评论头按来源（模型名或 manual）、`@`、Agent 名依次连接。本计划替代 PLAN-2；PLAN-2 的 Agent@模型 顺序作废，其余设计沿用。

现状：

- `ticket_core._comment_markdown` 只把 `--source` 写入 `### {来源} {时间}`；工单评论模板 `COMMENT.md` 相同，里程碑评论复用同一模板与函数。
- `ticket.py` 的 new/plan/comment/status/version/revise 与 `milestone.py` 的 new/plan/status 各自只声明 `--source`。
- 校验（`ticket.py` 的 `_validate_ticket` 与 `milestone.py` 的 `_validate_milestone`）只要求 Comments 中出现 `### ` 行且含 `基于 `。
- 规则与 skill 文档只描述 `--source` 一个来源字段。

本计划只改变评论的生成与校验，不改时间、Git 基线、状态流转、工单编号、评论只追加等规则，也不改写历史评论。

## 详细方案

### 1. 评论格式

新评论头格式如下（本文用 `{…}` 表示占位符；模板文件内沿用现有尖括号占位符约定，`COMMENT.md` 首行为 `###`、空格、来源占位符、`@`、Agent 占位符、空格、时间占位符）：

```
### {来源}@{Agent} {时间}
```

例：AI 写 `### deepseek-flash@lead 2026-12-22T22:30:00+08:00`；非 AI 操作 `### manual@manual {时间}`。`@` 前是来源（`--source`，实际模型名或 manual），`@` 后是 Agent 名（`--agent`），空格后是 CLI 生成的时间。评论头保持单行、`@` 只作为分隔符出现一次；空行、`基于 {Git 基线}`、正文结构不变。

### 2. 参数语义、来源与缺失处理

- `--source`：仍表示实际模型名（AI）或 `manual`（非 AI）；可沿用 `PI_MODEL` 取值示例。
- `--agent`：新增必填参数，写当前运行环境标识的 Agent 名：DSH 当前会话根 Agent 用 `lead`，被派生的子 Agent 用其分配的名称；由调用方在每次写入时显式传入，不从环境变量、配置文件或 Git 配置自动探测，也不设默认值。
- 非 AI 操作：`--source manual --agent manual`，评论头为 `### manual@manual {时间}`。
- 不再把 Agent 名混入 `--source`，也不允许用职责或工具名代替 Agent 名（`--agent` 写实例名，不写角色）。
- 缺失 `--agent`：argparse 在解析阶段报 `the following arguments are required: --agent`，退出码 2，不发生任何写入。
- `--agent` 与 `--source` 都必须是单个非空标识符：去首尾空白后不能为空，不能含任何空白字符（空格、制表符、换行）或 `@`。违反时抛出 `TicketError`（退出码 1），不写入。这样评论头可按「首个空格前、`@` 两侧」无歧义解析。

### 3. ticket_core 公共层

- 在 `ticket_core.py` 增加 `_clean_agent(value: str) -> str`：去首尾空白；拒绝空、含空白字符、含 `@`；错误文案「Agent 必须是非空标识符且不含 @」。把 `_clean_source` 收紧为同样规则，错误文案改为「来源必须是非空标识符（实际模型名或 manual）且不含 @」。
- `_comment_markdown(ctx, source, agent, content)`：模板渲染同时提供来源与 Agent 占位符，值分别为 `source` 与 `agent`；`COMMENT.md` 首行改为 `### {来源}@{Agent} {时间}` 对应的尖括号占位符写法。
- `_with_status_transition(text, target, content, source, agent, ctx)`：把 `agent` 传给 `_comment_markdown`，保证状态流转评论也带 Agent。
- 新增共享校验函数（例如 `_has_comment_header(comments: str) -> bool`），由 `ticket.py` 的 `_validate_ticket` 与 `milestone.py` 的 `_validate_milestone` 共用：Comments 中至少有一行匹配 `^### [^\s@]+(?:@[^\s@]+)? \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$`（即 `### {来源}@{Agent} {ISO-8601 时间}` 或旧格式 `### {来源} {ISO-8601 时间}`），并保留 `\n基于 ` 检查；两者缺失时仍报现行「Comments 缺少标准评论头」。评论正文里的普通 `### 小标题` 不含时间，不会被当作评论头。

### 4. ticket.py

六个写函数均新增必填参数 `agent: str`（放在 `source` 之后），并在函数入口、任何文件或锁操作之前调用 `_clean_agent(agent)`：

- `new_ticket(root, title, body, source, agent, target_version=None, comment=None)`：用 `_comment_markdown(ctx, source, agent, comment)` 渲染首条评论。
- `add_plan(root, ref, title, body, source, agent)`。
- `append_comment(root, ref, content, source, agent)`。
- `change_status(root, ref, target, content, source, agent)`：传 `_with_status_transition(old_text, target, content, source, agent, git_context(root))`。
- `change_version(root, ref, target, content, source, agent)`。
- `revise_ticket(root, ref, body, content, source, agent)`。
- `_build_parser` 为 new/plan/comment/status/version/revise 各加 `required=True` 的 `--agent`（帮助文字：当前运行的 Agent 名或 manual）；`main()` 透传 `args.agent`。只读的 check/list/sync 不变。

### 5. milestone.py

- `new_milestone(root, version, source, agent, content=None)`、`add_milestone_plan(root, version, title, body, source, agent)`、`change_milestone_status(root, version, target, content, source, agent)` 入口调用 `_clean_agent`，并把 `agent` 传给全部 `_comment_markdown` 调用点与 `_with_status_transition`。
- 释放流转：`change_milestone_status` 把同一 `source`、`agent` 传给 `_prepare_release_ticket_changes(root, version, content, source, agent, ctx)`，使 Ready to Release 工单自动写入的 Done 评论也使用带 Agent 的新格式；`_commit_milestone_release` 不生成评论，不改。
- CLI new/status/plan 各加 `required=True` 的 `--agent` 并透传；只读 list/check/sync/release 流程不新增参数。

### 6. 模板与文档同步

- `.agents/skills/ticket/templates/COMMENT.md`：首行按新格式改为 `### {来源}@{Agent} {时间}` 的尖括号占位符写法。
- `.agents/docs/rules/tickets/ticket-comments.md`：记录评论头新格式与解析顺序（首个空格前，`@` 左侧是来源/模型名、右侧是 Agent 名；空格后是时间）；`--source` 写实际模型名、`--agent` 写运行 Agent 名、非 AI 两者均 `manual`；两者为非空标识符、不含空白与 `@`；`--agent` 必填且缺失报错不写入；历史 `### {来源} {时间}` 评论保留原样、校验兼容。
- `.agents/docs/rules/milestones/milestone-documents.md`：new/plan 示例补 `--agent manual`，说明里程碑 Comments 与发布联动评论沿用同一评论头与 `--agent` 规则。
- `.agents/skills/ticket/SKILL.md` 与 `.agents/skills/milestone/SKILL.md`：所有写命令示例补 `--agent manual`；把 `--source` 规则段落改为分别说明 `--source`、`--agent`、`manual` 约定和缺失处理；保留 `PI_MODEL` 示例，仅用于 `--source`。
- 仓库内其余说明没有第二种评论来源写法；执行时再全局检索 `--source` 与「评论头 / 模型名」确认无遗漏。

### 7. 兼容边界

- 历史评论完全不改写、不批量补 Agent；旧格式（`### {来源} {时间}`，无 `@`）继续通过 `check`；新格式以 `@` 区分来源与 Agent。
- 回滚时旧校验 `^### .+$` 能接受新格式评论头，不会因新增字段导致已写评论失效。
- 破坏面仅限写命令的显式接口：升级后所有未带 `--agent` 的调用按设计失败，必须同步更新本仓库内文档示例与测试。

## 实施步骤

1. 改 `.agents/skills/ticket_core.py`：`_clean_source` 收紧、新增 `_clean_agent`、共享评论头校验函数；更新 `_comment_markdown`、`_with_status_transition` 签名与调用，以及 `_validate_ticket`。
2. 改 `.agents/skills/ticket/templates/COMMENT.md` 首行。
3. 改 `.agents/skills/ticket/scripts/ticket.py`：六个写函数签名、入口校验、评论生成调用、CLI `--agent` 及 `main()` 透传。
4. 改 `.agents/skills/milestone/scripts/milestone.py`：三个写函数与 `_prepare_release_ticket_changes` 增加 `agent`，更新所有评论生成调用、`_validate_milestone` 复用共享校验、CLI 加 `--agent` 并透传。
5. 改 `.agents/skills/ticket/tests/test_ticket.py`：现有直接调用补 `agent`（`source="manual"` 处 agent 用 `"manual"`），评论头断言改为 `### manual@manual {时间}`；新增用例：
   - new/plan/comment/status/version/revise 生成的评论头均为 `### {来源}@{Agent} {时间}`，同一模型不同 Agent 的评论头不同，`@` 只出现一次；
   - 缺 `--agent` 时各写子命令退出码 2 且目标文件字节不变；空、仅空白、含空白字符、含 `@` 的 `--agent`，以及含空白字符或 `@` 的 `--source` 被拒绝且不写入；
   - 只含历史格式评论的工单仍通过 `check_tree`，追加新评论后旧评论原文不变。
6. 改 `.agents/skills/milestone/tests/test_milestone.py`：补 `agent` 参数与断言，新增新、计划、状态评论与发布联动写入工单的 Done 评论都带 Agent 名与模型名的用例，以及 new/status/plan 缺 `--agent` 退出 2、历史评论兼容的用例。
7. 更新 `.agents/docs/rules/tickets/ticket-comments.md`、`.agents/docs/rules/milestones/milestone-documents.md`、`.agents/skills/ticket/SKILL.md`、`.agents/skills/milestone/SKILL.md`。
8. 运行下述验证命令与 `git diff` 复核；不执行 git add 或 commit。

## 详细验收标准

- [ ] `ticket.py new/plan/comment/status/version/revise` 与 `milestone.py new/plan/status` 的 `--agent` 均为必填；缺少时 argparse 退出码 2，且不产生任何文件改动；这些命令在同时给出 `--source` 与 `--agent` 时，新生成的评论头符合 `### {来源}@{Agent} {时间}`。
- [ ] `--source manual --agent manual` 生成 `### manual@manual {时间}`；同一来源、不同 Agent 名生成可区分的评论头（`@` 前为来源、`@` 后为 Agent 名）。
- [ ] `--agent` 为空、仅空白、含空白字符或 `@` 时失败（非零退出）且不写入；`--source` 含空白字符或 `@` 同样被拒绝。
- [ ] 里程碑 new/plan/status 评论与版本释放时自动写入工单的 Done 评论均带 `--agent` 与模型名，格式符合 `### {来源}@{Agent} {时间}`。
- [ ] 全仓历史评论保持原样、无补写 Agent；旧格式评论仍能通过 ticket 与 milestone 的 `check`；评论正文中的普通 `### ` 小标题不会被误判为评论头。
- [ ] 新评论只追加；时间、Git 基线、状态流转与发布规则未改变。
- [ ] 仓库内所有 `ticket.py`、`milestone.py` 写命令示例均带 `--agent`，规则文档与 COMMENT 模板一致且不再有「不写 Agent」的旧表述。
- [ ] `.venv/bin/python -m unittest discover -s .agents/skills/ticket/tests -v`、`.venv/bin/python -m unittest discover -s .agents/skills/milestone/tests -v` 全部通过；`.venv/bin/python -m compileall -q .agents` 通过；`.venv/bin/python .agents/skills/ticket/scripts/ticket.py check` 与 `.venv/bin/python .agents/skills/milestone/scripts/milestone.py check` 通过。

## 风险与恢复方式

- 破坏旧调用方式：所有写命令都要求 `--agent`，旧脚本或习惯调用会退出码 2。缓解：同步更新两个 skill 文档示例与全部测试；错误信息直接指明 `--agent`。
- 发布联动遗漏：`milestone.py` 有多处评论生成（含 `_prepare_release_ticket_changes`）。缓解：把 `agent` 作为必填参数贯穿，测试断言释放流转的 Done 评论头。
- 校验过严：若把正文小标题误当评论头或拒绝历史格式会破坏现有文档。缓解：共享校验只要求 Comments 内至少存在一条带 ISO 时间的标准评论头并保留 `基于 ` 检查；先对现有 docs 全量跑 check 验证。
- 特殊标识：来源或 Agent 名含空白、`@` 会被拒绝，使用普通标识名（如 `deepseek-flash`、`lead`、`router9/developer`）；文档说明该约束。
- 计划历史：PLAN-1 的括号格式与 PLAN-2 的 Agent@模型 顺序均作废但原文保留，当前计划为 PLAN-3；实现与后续评论一律以 PLAN-3 的 `来源@Agent` 格式为准。
- 恢复：改动集中在 `.agents/` 内的脚本、模板、文档与测试，可用 git 回退本次改动；已经写入的新格式评论属于追加历史，即使回退实现也仍能被旧校验接受，不迁移、不改写历史评论。

## 待确认事项

无。评论头格式 `### {来源}@{Agent} {时间}`（如 `deepseek-flash@lead`）、`--agent` 必填与 `manual@manual` 约定均按本计划执行。
