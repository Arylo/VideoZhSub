# VZS-6 远端数据缺少按行清理的删除途径

- 状态：ToDo
- 目标版本：未排期
- 当前计划：[PLAN-3](plan/PLAN-3.md)

## 背景

`videosub-cf` 只提供 `/sync/stat`、`/sync/pull`、`/sync/push`，没有任何删除路径。已经被写入的脏数据（联调时探针写入的一条 `tr` 行）只能靠 `wrangler d1 execute` 手工删，而且还要连带清理同一批写入产生的 `best` 行与两条 `rev` 记录，否则 `rev` 账本与 `best` 会和实际数据不一致。拒收路径只保证无效行不再写入，对已写入的脏数据没有出口。

## 目标

给远端数据一条受控的清理途径，能按行精确删除并处理连带的 `best`、`rev` 记录。

## 预期范围

### 包含

- 清理途径的方案与落地（接口或运维文档化的手工 SQL，含连带记录的处理与对 `rev` 账本的影响）。
- 对应验证。

### 不包含

- 通用管理后台或鉴权体系改造。
- 整表清空、整库重置类操作。

## 验收标准

- 能按行删除远端数据，且 `best`、`rev` 账本保持一致。
- 清理方式有文档或接口可循，并经过验证。

## 关联

- Worker 路由：[index.ts](../../../videosub-cf/src/index.ts)
- 推送实现：[push.ts](../../../videosub-cf/src/services/push.ts)
- 远端同步文档：[sync.md](../../../videosub/docs/sync.md)

## Comments

### deepseek-flash 2026-12-19T07:51:22+08:00

基于 develop@004899（tree 1b4de6）

2026-12-18 远端同步联调记录：Worker 无删除路径，探针写入的 tr 行只能手工删并要连带处理 best/rev。

### deepseek-flash 2026-12-19T07:53:09+08:00

基于 develop@004899（tree 1b4de6）

待清理的脏数据：`tr` 行 `line_id=__probe__`、`model_id=01M9YH80XZJJWBWZEKS8DS562B`，写入 rev `01MA4D5SGE6ED43X139F9PC56Z`（2026-12-18T19:04:12+08:00），同批还写了该行对应的 `best` 行与一条 `best` 侧 rev（created_at 为该时刻的毫秒时间戳附近）。

现状只能经 `wrangler d1 execute videosub --remote --command ...` 手工删除 `tr`/`best` 行和这两条 `rev` 记录；Worker 当前无删除接口。

### deepseek-flash 2026-12-19T07:54:47+08:00

基于 develop@004899（tree 1b4de6）

当前解决办法（应急）：用
```sh
cd videosub-cf
npx wrangler d1 execute videosub --remote --command "DELETE FROM best WHERE line_id='__probe__'; DELETE FROM tr WHERE line_id='__probe__'; DELETE FROM rev WHERE rev='01MA4D5SGE6ED43X139F9PC56Z' OR (source='best' AND created_at BETWEEN 1797591852550 AND 1797591852700);"
```
一次性清掉探针行及其 `best`/`rev` 记录。后续再按本单做受控的删除途径，避免继续手工 SQL。

### deepseek-flash@DSH 2026-12-23T01:02:18+08:00

基于 intergration/v0.2.0@077836（tree 380016）

新增当前计划：[PLAN-1](plan/PLAN-1.md)。

### deepseek-flash@DSH 2026-12-23T01:04:44+08:00

基于 intergration/v0.2.0@077836（tree 380016）

新增当前计划：[PLAN-2](plan/PLAN-2.md)，替代 [PLAN-1](plan/PLAN-1.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-23T01:23:57+08:00

基于 intergration/v0.2.0@077836（tree 380016）

新增当前计划：[PLAN-3](plan/PLAN-3.md)，替代 [PLAN-2](plan/PLAN-2.md)。变化与依据见新计划。
