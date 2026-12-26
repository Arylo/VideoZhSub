# VZS-5 D1 写入配额耗尽时的错误语义与客户端停手

- 状态：Ready to Dev
- 目标版本：未排期
- 当前计划：[PLAN-7](plan/PLAN-7.md)

## 背景

D1 免费版每日写入行数有上限（10 万行/天），配额打满后写入一律失败，Worker 没有区分这类失败，直接落成 `500 {"status":500,"message":"internal_error"}`。客户端把 500 当成普通 5xx，每页重试 3 次照样失败，本轮以“部分失败”收尾但不说明原因；只能另外去 Cloudflare 面板确认配额。此时本机待推编号会一直留着，重跑同步仍然报 500。

## 目标

写入配额这类失败有可辨认的错误语义，客户端遇到就停手并给出可读提示，文档写明配额与恢复时间的关系。

## 预期范围

### 包含

- Worker 侧把 D1 写入配额/写失败映射成明确的错误响应（状态码与文案在计划阶段定）。
- 客户端识别该错误后本轮不再推送，也不再重试同一页。
- 文档记录 D1 每日写入上限、配额耗尽时的表现与恢复时间（UTC 零点重置）。

### 不包含

- 变更 Cloudflare 套餐或配额额度。
- 服务端降低写入量的 batch 优化（另行评估）。

## 验收标准

- 配额耗尽时错误可辨，不必去面板比对。
- 客户端只尝试一次即停止本轮推送，并输出明确提示。
- 文档说明配额限制与恢复时间。

## 关联

- 客户端传输层：[remote.py](../../../videosub/services/remote.py)
- 远端同步文档：[sync.md](../../../videosub/docs/sync.md)
- Worker 错误处理：[index.ts](../../../videosub-cf/src/index.ts)

## Comments

### deepseek-flash 2026-12-19T07:51:21+08:00

基于 develop@004899（tree 1b4de6）

2026-12-18 远端同步联调记录：D1 每日写入配额打满后一律 500 internal_error，客户端重复重试且无提示。

### deepseek-flash 2026-12-19T07:53:08+08:00

基于 develop@004899（tree 1b4de6）

联调实况（2026-12-18）：首次同步推送 `line` 3127 行、`tr` 3157 行后开始 503；随后多轮在 `tr` 推送处报 500；分页降到 250 行、以及单行 push 同样 500。在 Cloudflare 面板确认 D1 每日写入上限 10 万行已超出很多。

探针单行于 2026-12-18T19:04:12+08:00 仍能写入成功，紧随其后的写入全部 500。本地待推编号保持原样，配额重置（UTC 零点 / 北京时间 08:00）后可重跑同步验证。

### deepseek-flash 2026-12-19T07:54:46+08:00

基于 develop@004899（tree 1b4de6）

当前解决办法（应急）：先停同步，本地待推编号原样保留；等 D1 每日写入配额重置（UTC 零点，即北京时间 08:00）后重跑 `cli/sync.py` 继续推，之前已推成功的不用重推。后续按本单方向改成 Worker 返回明确配额错误、客户端识别后立刻停手不重试，并在 `sync.md` 写明配额与恢复时间。

### deepseek-flash@DSH 2026-12-26T02:15:42+08:00

基于 intergration/v0.2.0@1de5a4（tree c2a3db）

新增当前计划：[PLAN-1](plan/PLAN-1.md)。

### deepseek-flash@DSH 2026-12-26T02:27:36+08:00

基于 intergration/v0.2.0@1de5a4（tree c2a3db）

新增当前计划：[PLAN-2](plan/PLAN-2.md)，替代 [PLAN-1](plan/PLAN-1.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-26T02:41:56+08:00

基于 intergration/v0.2.0@1de5a4（tree c2a3db）

新增当前计划：[PLAN-3](plan/PLAN-3.md)，替代 [PLAN-2](plan/PLAN-2.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-26T02:54:11+08:00

基于 intergration/v0.2.0@1de5a4（tree c2a3db）

新增当前计划：[PLAN-4](plan/PLAN-4.md)，替代 [PLAN-3](plan/PLAN-3.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-26T03:04:19+08:00

基于 intergration/v0.2.0@1de5a4（tree c2a3db）

新增当前计划：[PLAN-5](plan/PLAN-5.md)，替代 [PLAN-4](plan/PLAN-4.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-26T03:14:08+08:00

基于 intergration/v0.2.0@1de5a4（tree c2a3db）

新增当前计划：[PLAN-6](plan/PLAN-6.md)，替代 [PLAN-5](plan/PLAN-5.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-26T03:26:56+08:00

基于 intergration/v0.2.0@1de5a4（tree c2a3db）

新增当前计划：[PLAN-7](plan/PLAN-7.md)，替代 [PLAN-6](plan/PLAN-6.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-26T03:31:51+08:00

基于 feature/vzs-5-d1-daily-quota@1de5a4（tree c2a3db）

状态流转：`ToDo` → `Ready to Dev`。

PLAN-7 已经用户确认，方案完整自洽；已创建分支 feature/vzs-5-d1-daily-quota 与独立 worktree，准备开始开发。
