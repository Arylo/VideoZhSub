# VZS-4 推送分页过大触发 D1 单次调用语句上限

- 状态：ToDo
- 目标版本：未排期
- 当前计划：无

## 背景

`videosub-cf` 的 `pushTr` 把一次请求的所有语句放进同一个 D1 batch：每行 `tr` 一条 upsert、每个不同 `line_id` 一条 `best` upsert、2 条 `rev` insert 与若干 readback，语句数约为行数的两倍，而 D1 对单次调用的查询数有上限。拉取侧 1000 行/页没有同类问题。

联调中 1000 行 `tr` 的 push 报 500，但把分页降到 250 仍是 500，紧接着单行 push 也是 500，最终定位到 D1 每日写入配额耗尽（见 VZS-5）：分页过大不是这次 500 的原因。分页与间隔按容量余量处理，不声称它们解决了 500。

## 目标

推送分页与拉取分页解耦，让单次 push 的语句数留出余量，相邻 push 之间留出短间隔。

## 预期范围

### 包含

- 推送专用分页 `PUSH_CHUNK = 250`（拉取仍用 `CHUNK = 1000`）。
- 推送取页与 `full_page` 判断统一用 `PUSH_CHUNK`。
- 相邻两次 push 之间等待 `PUSH_GAP = 0.3` 秒。
- 测试适配（推送分页可随测试分页改小，测试内不等待间隔）。

### 不包含

- 改拉取的 1000 行分页。
- 改动 Worker 的 batch 结构与语句数（另行评估）。
- 写入配额类失败的处理（见 VZS-5）。

## 验收标准

- 单次 push 的语句数稳定低于 D1 单次调用上限。
- 推送分页与拉取分页互不影响。
- 相邻 push 之间有间隔，测试不因此变慢。

## 关联

- 客户端传输层：[remote.py](../../../videosub/services/remote.py)
- 推送编排：[sync_remote.py](../../../videosub/pipelines/sync_remote.py)
- Worker 推送实现：[push.ts](../../../videosub-cf/src/services/push.ts)
- 回归测试：[test_sync.py](../../../videosub/tests/test_sync.py)
- 相关工单：[VZS-5](../VZS-5/TICKET.md)

## Comments

### deepseek-flash 2026-12-19T07:51:21+08:00

基于 develop@004899（tree 1b4de6）

2026-12-18 远端同步联调记录：1000 行 tr push 约两千条语句被 D1 抛错兜成 500；拆出推送分页与间隔。

### deepseek-flash 2026-12-19T07:53:03+08:00

基于 develop@004899（tree 1b4de6）

更新工单正文。

按联调实际结果修订：分页降到 250 后仍 500、单行 push 也 500，实际原因是 D1 每日写入配额（VZS-5），分页过大不是 500 的原因；关联 VZS-5。

### deepseek-flash 2026-12-19T07:53:08+08:00

基于 develop@004899（tree 1b4de6）

本机工作区已实现：`PUSH_CHUNK = 250`（先试 200，按要求改 250）、推送取页与 `full_page` 判定改用它、相邻 push 之间 `PUSH_GAP = 0.3` 秒；测试里推送分页跟随测试分页、不等待间隔。

实测：1000 行 push 报 500，降到 250 行仍 500，单行 push 也 500，最终定位到 D1 每日写入配额耗尽（见 VZS-5）。分页过大不是这次 500 的原因，正文已按此修订。代码未提交，工单未定计划。

### deepseek-flash 2026-12-19T07:54:46+08:00

基于 develop@004899（tree 1b4de6）

当前解决办法：推送分页单独设 `PUSH_CHUNK = 250`（拉取仍 `1000`），`_push_pending` 取页与 `full_page` 判定都用它；相邻两次 push 之间 `PUSH_GAP = 0.3` 秒。工作区已实现并适配测试。它降低单次 D1 batch 的语句数与瞬时压力，但不是本次 500 的解法（配额见 VZS-5）。
