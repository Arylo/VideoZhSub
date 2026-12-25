# VZS-4 推送分页过大触发 D1 单次调用语句上限

- 状态：Ready to Release
- 目标版本：[v0.2.0](../../milestones/v0.2.0/MILESTONE.md)
- 当前计划：[PLAN-3](plan/PLAN-3.md)

## 背景

`videosub-cf` 的 `pushTr` 把一次请求的所有语句放进同一个 D1 batch：每行 `tr` 一条 upsert、每个不同 `line_id` 一条 `best` upsert、2 条 `rev` insert 与若干 readback，语句数约为行数的两倍，而 D1 对单次调用的查询数有上限。拉取侧 1000 行/页没有同类问题。

联调中 1000 行 `tr` 的 push 报 500，但把分页降到 250 仍是 500，紧接着单行 push 也是 500，最终定位到 D1 每日写入配额耗尽（见 VZS-5）：分页过大不是这次 500 的原因。分页与间隔按容量余量处理，不声称它们解决了 500。

分页值与推送间隔目前写在客户端代码里，云侧容量变化需发版才能调。

## 目标

推送分页与拉取分页解耦，让单次 push 的语句数留出余量，相邻 push 之间留出短间隔；分页值可由环境变量覆盖，无需改代码；云端把单次 push 的 D1 语句数与行数解耦，并明确 250 行的单次上限。

## 预期范围

### 包含

- 推送专用分页 `PUSH_CHUNK` 默认 250（拉取默认仍 `CHUNK = 1000`）。
- 拉取分页 `CHUNK` 与推送分页 `PUSH_CHUNK` 均可由环境变量覆盖：`ZHSUB_SYNC_CHUNK`（拉取，默认 1000）、`ZHSUB_SYNC_PUSH_CHUNK`（推送，默认 250）；未设、空、非整数或非正数时回退默认值。
- 环境变量名、默认值与说明定义在 `videosub/utils/env.py` 的 `SPEC`，并同步 `videosub/docs/config.md` 环境变量表与 `.env.example`（`.env.example` 由 `python cli/gen_env_example.py` 生成，不手改）。
- 推送取页与 `full_page` 判断统一用 `PUSH_CHUNK`。
- 相邻两次 push 之间等待 `PUSH_GAP = 0.3` 秒。
- 测试适配（推送分页可随测试分页改小、测试内不等待间隔）与环境变量覆盖/回退的回归测试。
- 云端 `pushTr` 降低单批 D1 语句数：逐行 `tr` upsert 合并为按整批 JSON 的批量 upsert 语句，`best` 重算合并为面向本批全部 `line_id` 的语句；保持现有回执语义（written / unchanged / conflict / rejected）与并列择优规则。
- 云端单批写入行数上限常量 MAX_PUSH_ROWS = 250（与客户端 PUSH_CHUNK 默认一致）；单次请求协议上限仍为 1000 行（超过返回 400）；请求超过 250 行时由云端按 250 行拆成多批顺序写入，每批独立事务、各自分配 rev，回执按请求顺序合并返回；顶层 `rev` 取最后一个产生写入的批次编号，全部无写入时为 `null`。
- 更新 `videosub-cf/README.md`（批大小、分批写入、每批独立 rev 与事务、顶层 rev 规则）。

### 不包含

- 改拉取分页默认值 1000（仍默认 1000，只允许环境变量覆盖）。
- 写入配额类失败的处理（见 VZS-5）。
- 云端下发常量（见 VZS-35）。

## 验收标准

- 推送分页默认 250、拉取分页默认 1000，设置 `ZHSUB_SYNC_CHUNK` / `ZHSUB_SYNC_PUSH_CHUNK` 后生效，非法值回退默认。
- 推送分页与拉取分页互不影响。
- 相邻 push 之间有间隔且测试不因此变慢。
- `python cli/gen_env_example.py --check` 通过，文档与 `SPEC` 一致。
- 超过 250 行但不超过 1000 行的请求成功、按批写入且回执与请求等长同序、不同批的 written 行各自持有本批 rev、顶层 rev 为最后写入批的编号；超过 1000 行返回 400；vitest 与 typecheck/lint 通过。

## 关联

- 客户端传输层：[remote.py](../../../videosub/services/remote.py)
- 推送编排：[sync_remote.py](../../../videosub/pipelines/sync_remote.py)
- Worker 推送实现：[push.ts](../../../videosub-cf/src/services/push.ts)
- Worker 常量：[constants.ts](../../../videosub-cf/src/constants.ts)
- Worker 文档：[README.md](../../../videosub-cf/README.md)
- Worker 回归测试：[server.test.ts](../../../videosub-cf/test/server.test.ts)
- 客户端回归测试：[test_sync.py](../../../videosub/tests/test_sync.py)
- 环境变量定义与 SPEC：[env.py](../../../videosub/utils/env.py)
- 配置文档：[config.md](../../../videosub/docs/config.md)
- 环境变量模板：[.env.example](../../../.env.example)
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

### deepseek-flash@Pi 2026-12-24T22:08:15+08:00

基于 feature/vzs-4-push-chunk-gap@077836（tree 380016）

更新工单正文。

补充环境变量覆盖：拉取分页 ZHSUB_SYNC_CHUNK（默认 1000）与推送分页 ZHSUB_SYNC_PUSH_CHUNK（默认 250）可由 .env 覆盖，非法值回退默认；环境变量定义进 env.py 的 SPEC，同步 config.md 与 .env.example；关联补 env.py、config.md、.env.example；不包含补云端下发常量（见 VZS-35）。

### deepseek-flash@Pi 2026-12-24T22:08:34+08:00

基于 feature/vzs-4-push-chunk-gap@077836（tree 380016）

新增当前计划：[PLAN-1](plan/PLAN-1.md)。

### deepseek-flash@Pi 2026-12-24T22:08:36+08:00

基于 feature/vzs-4-push-chunk-gap@077836（tree 380016）

目标版本：`未排期` → `v0.2.0`。

排入 v0.2.0 里程碑

### deepseek-flash@Pi 2026-12-24T22:08:37+08:00

基于 feature/vzs-4-push-chunk-gap@077836（tree 380016）

状态流转：`ToDo` → `Ready to Dev`。

计划已制定，可进入开发

### deepseek-flash@Pi 2026-12-24T22:26:30+08:00

基于 feature/vzs-4-push-chunk-gap@077836（tree 380016）

更新工单正文。

修订工单正文，将云端 pushTr 批量 upsert 与 best 批量重算、单次 push 250 行上限、README 批大小与 batch 结构说明纳入范围；不包含移除“改动 Worker 的 batch 结构与语句数”，并补充对应验收标准与关联文件。

### deepseek-flash@Pi 2026-12-24T22:26:44+08:00

基于 feature/vzs-4-push-chunk-gap@077836（tree 380016）

新增当前计划：[PLAN-2](plan/PLAN-2.md)，替代 [PLAN-1](plan/PLAN-1.md)。变化与依据见新计划。

### deepseek-flash@Pi 2026-12-24T22:44:01+08:00

基于 feature/vzs-4-push-chunk-gap@077836（tree 380016）

更新工单正文。

按新裁决修订云端范围与验收：单次请求协议上限保持 1000 行（超过返回 400）；云端单批写入上限为 MAX_PUSH_ROWS = 250，请求超过 250 行时按 250 行拆成多批顺序写入，每批独立事务、各自分配 rev，回执按请求顺序合并，顶层 rev 取最后一个产生写入的批次编号。

### deepseek-flash@Pi 2026-12-24T22:44:18+08:00

基于 feature/vzs-4-push-chunk-gap@077836（tree 380016）

新增当前计划：[PLAN-3](plan/PLAN-3.md)，替代 [PLAN-2](plan/PLAN-2.md)。变化与依据见新计划。

### deepseek-flash@Pi 2026-12-24T22:56:48+08:00

基于 feature/vzs-4-push-chunk-gap@077836（tree 380016）

当前解决办法与验证结果：

客户端：推送专用分页 `PUSH_CHUNK` 默认 250（拉取 `CHUNK` 默认仍 1000），两者可分别由 `ZHSUB_SYNC_CHUNK` / `ZHSUB_SYNC_PUSH_CHUNK` 覆盖，定义在 `videosub/utils/env.py` 的 `SPEC`，`videosub/docs/config.md` 与 `.env.example` 已同步；未设、空、非整数或非正数回退默认值。`_push_pending` 取页与 `full_page` 判定统一用 `PUSH_CHUNK`，相邻两次 push 之间等待 `PUSH_GAP = 0.3` 秒；测试已适配（推送分页跟随测试分页、不等待间隔），并补充环境变量覆盖/回退与间隔用例。

云端：`pushTr` 把逐行 `tr` upsert 合并为整批 JSON 批量 upsert，`best` 重算合并为批量语句；新增常量 `MAX_PUSH_ROWS = 250`（单批写入行数上限）与 `MAX_REQUEST_ROWS = 1000`（请求行数上限，超出返回 400）。请求超过 250 行时由云端按 250 行拆成多批顺序写入，每批独立事务并各自分配 rev，回执按请求顺序合并返回，顶层 `rev` 取最后写入批的编号（全部无写入为 null）。`videosub-cf/README.md` 已同步批大小、分批写入与顶层 rev 规则说明。

分页与间隔按容量余量处理，不是那次 500 的解法（D1 每日写入配额问题见 VZS-5）；云端下发常量见 VZS-35。

真实结果：
- `python -m unittest videosub.tests.test_sync`：Ran 50 tests，OK
- `python -m unittest videosub.tests.test_fetch`：Ran 21 tests，OK
- `python cli/gen_env_example.py --check`：通过（退出码 0）
- `cd videosub-cf && npm test`：Test Files 2 passed，Tests 49 passed；`npm run typecheck`（tsc --noEmit）与 `npm run lint:oxlint` 均通过（退出码 0）

改动尚未提交。

### deepseek-flash@Pi 2026-12-24T22:56:50+08:00

基于 feature/vzs-4-push-chunk-gap@077836（tree 380016）

状态流转：`Ready to Dev` → `In-progress`。

开始 VZS-4：客户端分页/环境变量/间隔与云端批量写入、分批上限实现复核

### deepseek-flash@Pi 2026-12-24T22:56:51+08:00

基于 feature/vzs-4-push-chunk-gap@077836（tree 380016）

状态流转：`In-progress` → `Ready to Release`。

客户端与云端实现复核完成，test_sync、test_fetch、gen_env_example --check、云端 vitest/typecheck/lint 通过，待提交
