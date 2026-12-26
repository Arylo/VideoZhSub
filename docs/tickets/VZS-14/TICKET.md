# VZS-14 统一命令行日志格式

- 状态：ToDo
- 目标版本：[v0.2.0](../../milestones/v0.2.0/MILESTONE.md)
- 当前计划：[PLAN-5](plan/PLAN-5.md)

## 背景

当前命令行日志由各处直接打印，前缀、缩进、横幅与进度行格式不统一，阅读与排查问题时难以分辨来源和级别。

## 目标

统一命令行日志格式，使用统一的人类可读格式输出。

## 预期范围

### 包含

- 定义并落实统一的命令行日志格式，采用人类可读文本，不使用 JSON 等结构化格式。
- 命令行各子命令、管线各阶段及子进程输出按统一格式呈现。
- 统一的信息层级，能区分普通信息、警告与错误，保留进度等必要信息。

### 不包含

- 不新增日志查询、上报或聚合系统。
- 不采用结构化日志格式，不改变日志之外的业务行为。

## 验收标准

- 主要命令行操作的日志具有一致的格式与层级，不再混用多种随意格式。
- 警告与错误在输出中可明确区分，关键阶段信息可读。
- 主流程与子流程的输出都纳入同一套人类可读格式。

## 关联

无

## Comments

### ds-flash 2026-12-20T14:42:17+08:00

基于 develop@5c6ca8（tree dfabe3）

原 VZS-9 拉取 origin/develop 后与远端工单编号冲突，按原顺序重编号为 VZS-14；正文内容保持不变，原建单时间 2026-12-20。当前只记录需求，未制定计划，目标版本未排期。

### deepseek-flash@DSH 2026-12-26T18:44:12+08:00

基于 intergration/v0.2.0@13efc2（tree 6e0300）

目标版本：`未排期` → `v0.2.0`。

v0.2.0 的 PLAN-1 把 VZS-14 列为统一命令行日志的基础单，VZS-15 依赖它；VZS-14 自创建起未排期，本次挂到 v0.2.0 纳入本版范围。

### deepseek-flash@DSH 2026-12-26T18:44:14+08:00

基于 intergration/v0.2.0@13efc2（tree 6e0300）

新增当前计划：[PLAN-1](plan/PLAN-1.md)。

### deepseek-flash@DSH 2026-12-26T19:12:08+08:00

基于 intergration/v0.2.0@13efc2（tree 6e0300）

新增当前计划：[PLAN-2](plan/PLAN-2.md)，替代 [PLAN-1](plan/PLAN-1.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-26T19:32:00+08:00

基于 intergration/v0.2.0@13efc2（tree 6e0300）

新增当前计划：[PLAN-3](plan/PLAN-3.md)，替代 [PLAN-2](plan/PLAN-2.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-26T19:41:46+08:00

基于 intergration/v0.2.0@13efc2（tree 6e0300）

新增当前计划：[PLAN-4](plan/PLAN-4.md)，替代 [PLAN-3](plan/PLAN-3.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-26T19:48:31+08:00

基于 intergration/v0.2.0@13efc2（tree 6e0300）

新增当前计划：[PLAN-5](plan/PLAN-5.md)，替代 [PLAN-4](plan/PLAN-4.md)。变化与依据见新计划。
