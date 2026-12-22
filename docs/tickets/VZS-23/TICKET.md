# VZS-23 工单评论同时记录 Agent 名与模型名

- 状态：Ready to Release
- 目标版本：[v0.2.0](../../milestones/v0.2.0/MILESTONE.md)
- 当前计划：[PLAN-3](plan/PLAN-3.md)

## 背景

工单评论头当前只记录来源与时间：来源由 `--source` 传入，填写当前模型的实际名称或 `manual`。多个 Agent 可能使用同一个模型，只凭模型名无法区分评论由哪个 Agent 产生；现有约束也要求来源不写 Agent 角色或工具名。

## 目标

工单评论在保留模型名记录的同时记录写入该评论的 Agent 名，使同一模型下不同 Agent 的评论可以区分。

## 预期范围

### 包含

- 调整 `ticket.py` 生成评论的逻辑，使 `new`、`plan`、`comment`、`status`、`version`、`revise` 追加的评论同时包含模型名与 Agent 名。
- 明确 Agent 名的来源与缺失时的处理方式，具体获取方式与显示格式由计划确定。
- 同步更新 `ticket.py` 的评论模板、校验逻辑，以及 `ticket` skill、工单 Comments 约束等相关文档。
- 兼容已有的历史评论，不要求旧评论补齐 Agent 名。

### 不包含

- 不改写、不回填既有评论。
- 不改变时间与 Git 基线的记录规则。
- 不涉及工单正文、状态流转与里程碑规则的调整；若里程碑评论与工单共用评论生成逻辑，兼容方式由计划确定。

## 验收标准

- 通过 ticket CLI 新追加的评论能同时看出所用模型名与 Agent 名，`manual` 操作按约定标识。
- 同一模型、不同 Agent 写入的评论可以区分。
- 历史评论保持原样，且 `ticket.py check` 校验通过。
- 模板、CLI 用法与文档中的评论格式说明保持一致。

## 关联

无

## Comments

### deepseek-flash 2026-12-21T14:04:27+08:00

基于 develop@8f7786（tree be2dd9）

按用户 2026-12-21 需求建单：「工单的评论, 除了模型名, 还要加上agent 名」。当前只记录需求，未制定计划，目标版本未排期。

### deepseek-flash 2026-12-22T22:22:06+08:00

基于 intergration/v0.2.0@0cef31（tree 51f8f5）

目标版本：`未排期` → `v0.2.0`。

纳入 v0.2.0：按里程碑计划 v0.2.0 的范围与第一批安排，VZS-23 修改 ticket、milestone 两个 CLI 的脚本、测试与说明。

### deepseek-flash 2026-12-22T22:22:32+08:00

基于 intergration/v0.2.0@0cef31（tree 51f8f5）

新增当前计划：[PLAN-1](plan/PLAN-1.md)。

### deepseek-flash 2026-12-22T22:22:34+08:00

基于 intergration/v0.2.0@0cef31（tree 51f8f5）

状态流转：`ToDo` → `Ready to Dev`。

PLAN-1 已写入：评论头改为 ### Agent (模型) 时间，ticket 与 milestone 写命令必填 --agent，缺失报错不写入，历史评论兼容不改写。

### deepseek-flash 2026-12-22T22:26:53+08:00

基于 intergration/v0.2.0@0cef31（tree 51f8f5）

新增当前计划：[PLAN-2](plan/PLAN-2.md)，替代 [PLAN-1](plan/PLAN-1.md)。变化与依据见新计划。

### deepseek-flash 2026-12-22T22:31:17+08:00

基于 intergration/v0.2.0@0cef31（tree 51f8f5）

新增当前计划：[PLAN-3](plan/PLAN-3.md)，替代 [PLAN-2](plan/PLAN-2.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-22T22:46:05+08:00

基于 feature/vzs-23-comment-agent@0cef31（tree 51f8f5）

状态流转：`Ready to Dev` → `In-progress`。

进入开发：按 PLAN-3 在 feature/vzs-23-comment-agent 分支实施来源@Agent 评论头与必填 --agent。

### deepseek-flash@DSH 2026-12-22T22:46:05+08:00

基于 feature/vzs-23-comment-agent@0cef31（tree 51f8f5）

状态流转：`In-progress` → `Ready to Release`。

开发与验证完成：评论头改为 来源@Agent 时间，ticket 六个写命令与 milestone 三个写命令的 --agent 必填，非法值报错不写入，兼容历史评论。同步更新规则、skill、模板与测试；compileall、ticket.py check、milestone.py check 通过，ticket 与 milestone 测试各 24 项通过。
