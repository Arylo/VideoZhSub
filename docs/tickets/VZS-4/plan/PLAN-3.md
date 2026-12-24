# PLAN-3 云端按 250 行内部分批与 1000 行请求上限

- 制定时间：2026-12-24T22:44:18+08:00
- Git 基线：feature/vzs-4-push-chunk-gap@077836（tree 380016）
- 工作区：未提交修改 16 项（HEAD tree 不包含）
- 替代计划：[PLAN-2](PLAN-2.md)

## 目标与依据

依据 VZS-4 工单新裁决：单次 push 的请求协议上限保持 1000 行（超过返回 400），云端不要把超过 250 行的请求直接拒绝，而是自行按 250 行拆成后续批次顺序处理；每批独立事务、各自分配 rev，回执按请求顺序合并返回，顶层 `rev` 取最后一个产生写入的批次编号，全部无写入时为 `null`。单批不超过 250 行时行为与原来一致。

现状：

- 客户端工作区已完成（未提交）：`videosub/services/remote.py` 的 `CHUNK` / `PUSH_CHUNK` 支持环境变量覆盖（默认 1000 / 250），`PUSH_GAP = 0.3`；`sync_remote._push_pending` 按 `PUSH_CHUNK` 取页并等待间隔；`env.py` 的 `SPEC`、`docs/config.md`、`.env.example` 与 `test_sync.py` 已同步。
- 云端 `pushTr` 已完成单批批量写入：`tr` 与 `best` 各合并为一条按整批 JSON（`json_each`）的语句，回执语义与并列择优规则保持不变。
- 云端当前在 `push.validators.ts` 与 `push.ts` 中把请求超过 250 行直接返回 400，未做内部分批；`constants.ts` 只有 `MAX_PUSH_ROWS = 250` 与拉取用的 `MAX_BATCH = 1000`。
- 旧计划保留：`PLAN-1`（客户端分页环境变量覆盖）、`PLAN-2`（客户端覆盖验收与云端单批批量写入/250 行上限）；本计划替代 `PLAN-2`，补充按新裁决调整的云端内部分批、请求协议上限与跨批非原子限制。

## 详细方案

### 1. 云端常量（videosub-cf/src/constants.ts）

- 保留 `MAX_PUSH_ROWS = 250`，语义改为**单批写入行数上限**（与客户端 `PUSH_CHUNK` 默认一致）。
- 新增 `MAX_REQUEST_ROWS = 1000`，语义为**单次 push 请求协议上限**。
- `MAX_BATCH = 1000` 保持不动，继续供 `pull` 分页使用。

### 2. 请求校验（videosub-cf/src/services/push.validators.ts）

- `array()` 的上限从 `MAX_PUSH_ROWS` 改为 `MAX_REQUEST_ROWS`，超过 1000 行仍抛出 `BadRequest`（HTTP 400）。
- `parseLineRows` / `parseTrRows` 仍在整次请求范围内做字段校验与重复 `id` / `line_id` 拒绝，不因分批放宽。

### 3. 内部分批（videosub-cf/src/services/push.ts）

- `push()` 校验 `rawRows` 为数组；先按表类型解析整次请求为一个数组（`LineInput[]` 或 `TrInput[]`），解析失败仍整次请求返回 400 且不写入。
- 将解析后的行按 `MAX_PUSH_ROWS`（250）切片；逐批顺序调用现有 `pushLine` / `pushTr`，每批各自执行现有 `db.batch()`，因此每批一个独立事务、各自分配新的 `candidate` ULID（`tr` 批还各自分配 `bestCandidate`），不改变单批内部逻辑。
- 合并各批 `results`（`concat`），保持请求行顺序且总长度与请求相等；逐批累积顶层 `rev`：若该批 `rev !== null` 则更新为最后一个非空批次编号；全部批次均无写入时顶层 `rev` 为 `null`。
- 空数组直接返回 `{ rev: null, results: [] }`；不超过 250 行的请求只切出一批，行为与当前实现完全一致。
- 保持每批内部 400 语义：若某批 `line` 出现不可变内容冲突，该批抛出 `BadRequest` 并使整次请求返回 400；先前已提交的批次不回滚（跨批非原子，作为已知限制记录在文档、计划与后续风险中）。

### 4. 回归测试（videosub-cf/test/server.test.ts）

- 更新畸形批次用例：请求超过 1000 行（`line` 与 `tr`）返回 400，且不写入。
- 新增 `tr` 多批用例（300 行与 600 行）：请求成功；`results` 与请求等长同序；全部 `tr` 与 `best` 落库且 `best` 按规则重算；不同批的 `written` 行各自持有本批 `rev`（每 250 行为一组且互不相同）；顶层 `rev` 等于最后产生写入批次的编号；核对 `rev` 表中 `tr:<model>` 与 `best` 的条数与批数一致。
- 新增 `line` 超过 250 行（如 300 行）的分批用例：请求成功、结果等长同序、全部落库、两批 `written` 行分属不同 rev、顶层 rev 为第二批编号。
- 补充全批无写入（如多批全部 `rejected` 或全部 `unchanged`）时顶层 `rev` 为 `null`，以及最后一批无写入时顶层 `rev` 保留前一个写入批编号的边界用例。
- 保留原有 ≤250 行单批用例（含 250 行 `tr` / `line`、批量语句数固定、混合回执与并列择优）并保持通过。

### 5. 文档（videosub-cf/README.md）

- 更新数据与流章节的批大小与 rev 说明：请求协议最多 1000 行，云端内部按 250 行拆批顺序写入；每个内部批实际写入行共用一个新 ULID，不同批各自分配 rev。
- 更新 `POST /sync/push`：请求最多 1000 行（超过返回 400），超过 250 行由云端按 250 行顺序分批处理；空数组合法但无写入。
- 更新「返回」说明：`written` 行的 `rev` 是它所在内部批的编号；顶层 `rev` 是最后一个产生写入的批次编号，全部无写入时为 `null`；客户端仍须按 `results[i].rev` 逐条处理，不能把顶层 `rev` 套给所有行。
- 更新事务说明：每个内部批各自在一个 D1 batch 事务内完成；**跨批非原子**，后续批失败（如 `line` 冲突返回 400）时先前批已经提交且不回滚，这是已知限制；说明重复推送幂等与按冲突 `rev` 补拉的恢复方式。
- 更新实现说明：250 行内部拆批循环逐批调用单批写入，每批语句数与回执语义不变。

### 6. 客户端复核

- 不修改客户端实现，只运行回归验证：`python -m unittest videosub.tests.test_sync`、`python -m unittest videosub.tests.test_fetch`、`python cli/gen_env_example.py --check`、`python .agents/skills/ticket/scripts/ticket.py check`。
- `videosub/docs/sync.md` 保持不变。

## 实施步骤

1. 用 `ticket.py revise` 修订 `docs/tickets/VZS-4/TICKET.md` 的云端包含项与验收标准（本计划前已完成）。
2. 用 `ticket.py plan` 新增 `PLAN-3`（本文件），保留 `PLAN-1`、`PLAN-2`。
3. 修改 `videosub-cf/src/constants.ts`：保留 `MAX_PUSH_ROWS = 250`，新增 `MAX_REQUEST_ROWS = 1000`。
4. 修改 `videosub-cf/src/services/push.validators.ts`：`array()` 上限改用 `MAX_REQUEST_ROWS`，错误信息同步。
5. 修改 `videosub-cf/src/services/push.ts`：`push()` 按表解析整次请求后以 `MAX_PUSH_ROWS` 切片，逐批顺序调用 `pushLine` / `pushTr`，合并结果并按最后非空批次设置顶层 `rev`。
6. 修改 `videosub-cf/test/server.test.ts`：更新超过 1000 行返回 400 的断言，新增 300/600 行 `tr` 分批、300 行 `line` 分批、顶层 rev 边界与全部无写入用例。
7. 更新 `videosub-cf/README.md` 的批大小、内部分批、每批独立 rev/事务、顶层 rev 与跨批非原子限制说明。
8. 运行云端验证：`cd videosub-cf && npm test`、`npm run typecheck`、`npm run lint:oxlint`、`npm run lint:formatter`，修到全部通过并记录真实输出。
9. 运行客户端与工单复核：`python -m unittest videosub.tests.test_sync`、`python -m unittest videosub.tests.test_fetch`、`python cli/gen_env_example.py --check`、`python .agents/skills/ticket/scripts/ticket.py check`。
10. 复核 `git diff` 范围，确认未修改 `videosub/docs/sync.md`、工单状态仍为 `Ready to Dev`，不执行 `git add` / `git commit`。

## 详细验收标准

- [ ] `constants.ts` 定义 `MAX_PUSH_ROWS = 250`（单批写入）与 `MAX_REQUEST_ROWS = 1000`（请求协议），`MAX_BATCH` 继续用于拉取。
- [ ] `push.validators.ts` 对超过 1000 行的请求返回 400；1000 行以内不被校验拒绝。
- [ ] 超过 250 行但不超过 1000 行的请求成功，云端按 250 行切片顺序写入多批；空请求与 ≤250 行单批行为保持原样。
- [ ] 300/600 行 `tr` 请求：`results` 与请求等长同序；全部 `tr` 落库且 `best` 按并列择优规则重算；不同批的 `written` 行各持本批 `rev`；顶层 `rev` 等于最后一个产生写入的批次编号。
- [ ] 超过 250 行的 `line` 请求成功分批，回执等长同序、全部落库、不同批 `written` 行 rev 分属各批、顶层 `rev` 为最后写入批编号。
- [ ] 全部批次均无写入（全 `rejected` / 全 `unchanged`，含多批）时顶层 `rev` 为 `null`；最后一批无写入时顶层 `rev` 保留此前最后一个写入批编号。
- [ ] 原有 ≤250 行单批用例继续通过，包括 250 行 `tr` / `line`、批量语句数固定、混合回执、并列择优与单批事务回滚。
- [ ] 每批仍各自使用一个 `db.batch` 事务；批内失败整批回滚，跨批失败不回滚先前批（已知限制明确记录）。
- [ ] `videosub-cf/README.md` 与实际行为一致：请求上限 1000、内部分批 250、每批独立 rev/事务、顶层 rev 规则、跨批非原子限制与恢复方式。
- [ ] `cd videosub-cf && npm test`、`npm run typecheck`、`npm run lint:oxlint`、`npm run lint:formatter` 全部通过。
- [ ] `python -m unittest videosub.tests.test_sync`、`python -m unittest videosub.tests.test_fetch`、`python cli/gen_env_example.py --check`、`python .agents/skills/ticket/scripts/ticket.py check` 全部通过。
- [ ] 未修改 `videosub/docs/sync.md`，工单状态保持 `Ready to Dev`，未执行 `git add` / `git commit`。

## 风险与恢复方式

- **跨批非原子（已知限制）**：每个内部批是独立的 D1 `db.batch` 事务。若后续批发生错误（例如 `line` 批内出现不可变内容冲突返回 400，或 D1 写入失败返回 500），先前批次已经提交且不会回滚；此时整次请求返回错误，但部分行已写入并各自持有 `rev`。恢复方式：客户端按原样重推整批是幂等的——已写入且内容相同的行返回 `unchanged` 并带回原 `rev`，`line` 冲突需按错误与冲突行的现有 `rev` 另行 `pull` 后修正内容；`tr` 的合并由服务器按分数/更新时间规则幂等裁决。文档中明确此限制，不声称跨批原子。
- 请求解析与写入范围：整次请求在分批前统一解析校验，重复 `id` / `line_id` 与畸形字段仍整次 400 且不写入，避免把同一批内的重复键拆到不同批绕过校验。
- 顶层 `rev` 语义：`written` 行的 `rev` 必须取各自批次的编号；只有顶层 `rev` 取最后非空批次。测试覆盖混合批次与末批无写入，客户端仍按 `results[i].rev` 逐条写回，不把顶层 `rev` 套给所有行。
- 分批性能与语句数：每批仍固定语句数（`tr` 为 1 条批量 upsert + 1 条 best 重算 + 2 条 rev insert + 按 `READ_CHUNK` 分块的 readback）；请求最多 1000 行即最多 4 批，回归测试覆盖 300/600 行并设置足够超时。
- 回执顺序：按切片顺序 `concat` 结果，保证与请求等长同序；若实现顺序错误，测试的逐行 `id` 与状态断言会直接失败。
- 恢复：本次改动只涉及 `videosub-cf/src/constants.ts`、`videosub-cf/src/services/push.validators.ts`、`videosub-cf/src/services/push.ts`、`videosub-cf/test/server.test.ts`、`videosub-cf/README.md` 与工单文档；可用 `git diff` / `git checkout -- <file>` 回退对应文件（需用户授权），不修改 `videosub/docs/sync.md`。

## 待确认事项

无。按新裁决执行：请求协议上限保持 1000 行（超过返回 400）、单批写入上限 `MAX_PUSH_ROWS = 250`、超过 250 行由云端内部分批顺序处理、每批独立事务与 rev、顶层 rev 取最后写入批编号、旧计划保留并新增 PLAN-3。
