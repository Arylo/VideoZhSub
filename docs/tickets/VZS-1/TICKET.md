# VZS-1 清理 0004 迁移保留的旧备份表

- 状态：Ready to Release
- 目标版本：[v0.2.0](../../milestones/v0.2.0/MILESTONE.md)
- 当前计划：[PLAN-3](plan/PLAN-3.md)

## 背景

本文（含标题）所称“0004”指 [`videosub/migrations/0004_sync.sql`](../../../videosub/migrations/0004_sync.sql)。v0.1.0 的 `0004_sync.sql` 迁移保留 `_old_model_0004`、`_old_tr_0004`、`_old_tr_sec_0004` 作为升级回滚的旧数据留底。清理时间与具体方案尚未确认；详细迁移方式与验证在制定工单计划时明确。

## 目标

清理 `0004_sync.sql` 迁移留下的三张旧备份表，移除升级留底数据。

## 预期范围

### 包含

- 清理 `_old_model_0004`、`_old_tr_0004`、`_old_tr_sec_0004`。
- 补齐与清理相关的升级、恢复说明及验证。

### 不包含

- `0004_sync.sql` 迁移之外的其他备份表或无关数据。
- 与旧备份表清理无关的业务改造。

## 验收标准

- 三张 `0004_sync.sql` 迁移的旧备份表按经确认的方案清理完毕。
- 对应验证通过，升级与恢复文档保持准确。

## 关联

- 迁移文件：[0004_sync.sql](../../../videosub/migrations/0004_sync.sql)
- 参考：[升级与恢复本地数据库](../../../videosub/docs/upgrade.md)

## Comments

### ds-flash 2026-12-18T21:22:19+08:00

基于 develop@aaa83dcabd3d50f3995785c3c3e6baaa094a0f89（tree 381343）

从 docs/plan/v0.2.0.md 的已确认事项建单：清理 0004 迁移保留的三张旧备份表。当前只建单，不实施删表，也未制定实施计划。

### ds-flash 2026-12-18T21:27:06+08:00

基于 develop@aaa83dcabd3d50f3995785c3c3e6baaa094a0f89（tree 381343）

目标版本：`v0.2.0` → `未排期`。

VZS-1 尚未确认在 v0.2.0 完成，目标版本改为未排期；对应版本计划不再保留。

### ds-flash 2026-12-18T21:27:06+08:00

基于 develop@aaa83dcabd3d50f3995785c3c3e6baaa094a0f89（tree 381343）

更新工单正文。

删除正文中尚未确认的 v0.2.0 归属、清理安排与版本入口；保留 0004 旧表清理范围与升级文档参考。

### ds-flash 2026-12-18T21:41:24+08:00

基于 develop@aaa83dcabd3d50f3995785c3c3e6baaa094a0f89（tree 381343）

更新工单正文。

明确“0004”指 videosub/migrations/0004_sync.sql，并在背景与关联区补充迁移文件链接。

### deepseek-flash@DSH 2026-12-22T22:56:32+08:00

基于 intergration/v0.2.0@3028b7（tree 08ad30）

目标版本：`未排期` → `v0.2.0`。

VZS-1 属于 v0.2.0 里程碑范围，按里程碑计划排入该版本。

### deepseek-flash@DSH 2026-12-22T22:56:32+08:00

基于 intergration/v0.2.0@3028b7（tree 08ad30）

新增当前计划：[PLAN-1](plan/PLAN-1.md)。

### deepseek-flash@DSH 2026-12-22T22:56:32+08:00

基于 intergration/v0.2.0@3028b7（tree 08ad30）

状态流转：`ToDo` → `Ready to Dev`。

PLAN-1 已写入，方案与待确认事项待用户审阅；确认计划后再等待明确的开始指令。

### deepseek-flash@DSH 2026-12-22T22:58:48+08:00

基于 intergration/v0.2.0@3028b7（tree 08ad30）

状态流转：`Ready to Dev` → `In-progress`。

用户已确认 PLAN-1 并指示开始实现；切出 feature 分支按计划实现 0006 迁移、更新升级说明与测试。

### deepseek-flash@DSH 2026-12-22T23:06:16+08:00

基于 feature/vzs-1-drop-0004-backups@3028b7（tree 08ad30）

新增当前计划：[PLAN-2](plan/PLAN-2.md)，替代 [PLAN-1](plan/PLAN-1.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-22T23:07:39+08:00

基于 feature/vzs-1-drop-0004-backups@3028b7（tree 08ad30）

新增当前计划：[PLAN-3](plan/PLAN-3.md)，替代 [PLAN-2](plan/PLAN-2.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-22T23:28:35+08:00

基于 intergration/v0.2.0@c6342a（tree ee06ba）

状态流转：`In-progress` → `Ready to Release`。

完成实现与验证并合入 intergration/v0.2.0：新增 0006 迁移删除旧备份表，升级指南改为通用流程。
