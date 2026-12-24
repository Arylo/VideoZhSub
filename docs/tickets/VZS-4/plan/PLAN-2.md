# PLAN-2 客户端分页环境变量覆盖与云端 pushTr 批量写入

- 制定时间：2026-12-24T22:26:44+08:00
- Git 基线：feature/vzs-4-push-chunk-gap@077836（tree 380016）
- 工作区：未提交修改 10 项（HEAD tree 不包含）
- 替代计划：[PLAN-1](PLAN-1.md)

## 目标与依据

依据 VZS-4 工单：客户端推送分页与拉取分页解耦并支持环境变量覆盖；云端降低单批 `pushTr` 的 D1 语句数，并把单次 push 行数上限明确为 250。

现状：

- 客户端工作区已完成（未提交）：`videosub/services/remote.py` 的 `CHUNK` / `PUSH_CHUNK` 从 `ZHSUB_SYNC_CHUNK` / `ZHSUB_SYNC_PUSH_CHUNK` 读取（默认 1000 / 250，非法值回退），`PUSH_GAP = 0.3`；`sync_remote._push_pending` 取页与 `full_page` 判定都用 `PUSH_CHUNK`，相邻 push 之间等待 `PUSH_GAP`；`env.py` 的 `SPEC`、`docs/config.md`、`.env.example` 已同步；`test_sync.py` 已适配并覆盖环境变量与间隔。
- 云端 `videosub-cf` 的 `pushTr` 仍按行生成 `tr` upsert、按 `line_id` 生成 `best` upsert，语句数随行数线性增长；`push()` 的上限仍是 1000。
- PLAN-1 只覆盖客户端环境变量覆盖；本计划在其基础上补充云端批量写入与 250 行上限，并覆盖客户端已完成项的验收。

## 详细方案

### 1. 客户端（已实现，纳入本计划验收）

- `videosub/services/remote.py`：`_env_int` 解析正整数，未设/空/空白/非整数/非正数回退默认；`CHUNK = _env_int(SYNC_CHUNK, 1000)`、`PUSH_CHUNK = _env_int(SYNC_PUSH_CHUNK, 250)`；`PUSH_GAP = 0.3`；`pull` / `push` 错误文案与 docstring 按 `CHUNK` 显示。
- `videosub/pipelines/sync_remote.py`：`_push_pending` 取页与 `full_page` 判定用 `PUSH_CHUNK`；相邻两次成功 push 之间 `time.sleep(PUSH_GAP)`，单页不等待。
- `videosub/utils/env.py`：`SPEC` 新增 `ZHSUB_SYNC_CHUNK`（默认 1000）与 `ZHSUB_SYNC_PUSH_CHUNK`（默认 250）；`.env.example` 由 `python cli/gen_env_example.py` 生成；`videosub/docs/config.md` 与 `env.render_doc_table()` 一致；不改 `videosub/docs/sync.md`。
- `videosub/tests/test_sync.py`：`FakeApi.PUSH_CHUNK` 跟随 `CHUNK`、`PUSH_GAP = 0`；`ChunkEnvTests` 覆盖默认值、单设/双设与非法值回退；`SyncFlowTests` 覆盖多页 push 间 sleep 与单页不 sleep。

### 2. 云端常量与上限（videosub-cf）

- `src/constants.ts`：新增单次 push 行数上限常量 `PUSH_MAX_ROWS = 250`（命名清晰、供 `push.ts` 引用）。
- `src/services/push.ts` 的 `push()`：用 `PUSH_MAX_ROWS` 替换 1000 校验，`rows.length > PUSH_MAX_ROWS` 返回 `400`，错误信息写明 `at most 250`。

### 3. 云端 `pushTr` 批量语句（videosub-cf/src/services/push.ts）

- 接受行仍先逐行校验并过滤 `rejected`，`rows` 为空时直接返回原回执。
- `tr` 写入合并为一条按整批 JSON（`json_each`）的 `INSERT INTO tr ... SELECT ... ON CONFLICT (line_id, model_id) DO UPDATE`：以 `excluded` 更新 `engine`、`text`、`score`、`created_at`、`updated_at`、`rev`；`setWhere` 保持原条件——现有 `score IS NULL`、或现有 `score < 新 score`、或同分且现有 `updated_at < 新 updated_at` 才覆盖，其余保持原行（回读后判 `conflict` / `unchanged`）。
- `best` 重算合并为一条面向本批全部 `line_id` 的语句：用窗口函数按 `line_id` 分区、`score DESC, updated_at DESC, (model_id = 当前 best.model_id) DESC, model_id ASC` 排序取每行第一名；候选仅限 `typeof(score) IN ('integer','real')` 且分数位于 `[0, 100]`；`ON CONFLICT (line_id) DO UPDATE` 的 `setWhere` 保持原差异判断（各业务字段与 null-safe `score` 任一不同才更新）。保留同分同 `updated_at` 时当前 best 的 model 优先、无 best 时 `model_id` 升序决胜。
- 保留两条 `rev` insert（`tr` 流与 `best` 流，各自仅在实际有新行时写入）与按 `READ_CHUNK` 分块的 readback；全部语句仍在同一个 `db.batch()` 事务中。回执的 `written` / `unchanged` / `conflict` / `rejected` 判定与顶层 `rev` 语义不变。

### 4. 云端测试与文档

- `test/server.test.ts`：把原有 1000 行相关断言调整为 250 行；补充超过 250 行（如 251 行 `line` 与 `tr`）返回 400 且无写入；补充多行、多 `line_id` 一次 `tr` push 的批量 upsert 与 best 重算用例，覆盖并列择优（当前 best model 优先）、`written` / `unchanged` / `conflict` / `rejected` 混合回执、`best` 仅在有变化时产生新 rev。
- `README.md`：`/sync/push` 说明改为单批至多 250 行；补充分批结构说明：`tr` 与 `best` 使用按批 JSON 的批量 upsert，语句数不随行数线性增长，仍与 `rev`、readback 在同一 D1 batch 事务。

## 实施步骤

1. 修订 `docs/tickets/VZS-4/TICKET.md` 正文，纳入云端范围并更新验收标准与关联（本计划前已完成）。
2. 在 `videosub-cf` 安装依赖（`npm install`）。
3. 修改 `videosub-cf/src/constants.ts` 增加 `PUSH_MAX_ROWS = 250`。
4. 修改 `videosub-cf/src/services/push.ts`：替换 `push()` 上限校验；重写 `pushTr` 的 `tr` 批量 upsert 与 `best` 批量重算，保持事务、rev 与回执语义。
5. 修改 `videosub-cf/test/server.test.ts`：调整 1000 行用例为 250 行，新增 250 行上限、批量 tr 与 best 重算（含并列与混合回执）用例。
6. 更新 `videosub-cf/README.md` 的批大小与 batch 结构说明。
7. 验证云端：`cd videosub-cf && npm install`、`npm test`、`npm run typecheck`、`npm run lint:oxlint`（以及 `npm run lint:formatter` 检查格式）。
8. 复核客户端：`python -m unittest videosub.tests.test_sync`、`python -m unittest videosub.tests.test_fetch`、`python cli/gen_env_example.py --check`、`python .agents/skills/ticket/scripts/ticket.py check`。
9. 复核 `git diff` 范围，确认未修改 `videosub/docs/sync.md`，不执行 git add / commit，不改变工单状态（保持 `Ready to Dev`）。

## 详细验收标准

- [ ] 客户端：未设变量时 `CHUNK == 1000`、`PUSH_CHUNK == 250`、`PUSH_GAP == 0.3`；单设/双设环境变量生效且互不影响；空串、空白、`abc`、`2.5`、`1e3`、`0`、`-5`、`10 20` 均回退默认值。
- [ ] 客户端：`_push_pending` 取页与 `full_page` 使用 `PUSH_CHUNK`；相邻多页 push 调 `time.sleep(PUSH_GAP)`，单页不等待；测试内不真实等待。
- [ ] 客户端：`env.SPEC` 含两个新变量，`python cli/gen_env_example.py --check` 退出码 0，`config.md` 与 `SPEC` 一致，`videosub/docs/sync.md` 未改。
- [ ] 云端：`constants.ts` 定义 250 行上限，`push()` 超过 250 行返回 400（错误信息含新上限），250 行以内正常处理。
- [ ] 云端：单批多行、多 `line_id` 的 `tr` push 只使用一条 `tr` 批量 upsert 与一条 `best` 批量重算语句；D1 语句数不随行数线性增长；vitest 覆盖批量 upsert 与 best 重算。
- [ ] 云端：`tr` 覆盖条件与并列择优规则保持（更高分或同分更新时间更新才覆盖；best 按 `score DESC, updated_at DESC, 当前 best model 优先, model_id ASC`，仅有限且 0..100 分数参与，胜出内容无变化不更新 best rev）。
- [ ] 云端：混合批次回执保持原顺序与语义（`written` / `unchanged` / `conflict` / `rejected`），整批与 `rev`、readback 在同一 D1 batch 事务，任一步失败全部回滚。
- [ ] 云端：`videosub-cf/README.md` 批大小与 batch 结构说明与实际一致。
- [ ] 验证通过：`python -m unittest videosub.tests.test_sync`、`python -m unittest videosub.tests.test_fetch`、`python cli/gen_env_example.py --check`、`ticket.py check`；`cd videosub-cf && npm test`、`npm run typecheck`、`npm run lint:oxlint` 全部通过。

## 风险与恢复方式

- D1 绑定参数上限：批量语句通过单个 JSON 参数配合 `json_each` 传入，不按行绑定参数；readback 仍按 `READ_CHUNK` 分块。若 JSON 参数或 SQL 超限，优先缩短语句而非拆事务。
- SQLite 窗口函数与 `ON CONFLICT` 兼容性：实现后在本地 D1（miniflare）跑完整 vitest 回归，重点验证并列择优与只更新有变化 best 的行为。
- 回执语义回归：保留原有 `tr` 与 `best` 相关测试并新增混合批次用例；失败时以原逐行实现为回退基准。
- 依赖安装耗时：`npm install` 可能超过单次命令等待时间，改为后台执行并查看日志确认进度，不盲目重试。
- 测试模块状态：客户端环境变量用例通过 `importlib.reload` 并在 cleanup 恢复；不引入真实 sleep。
- 恢复：云端改动仅涉及 `videosub-cf/src/constants.ts`、`src/services/push.ts`、`test/server.test.ts`、`README.md`；客户端改动保持工作区现状，可用 git 回退对应文件；不修改 `videosub/docs/sync.md` 与工单状态。

## 待确认事项

无。云端单次 push 上限 250 与客户端 `PUSH_CHUNK` 默认一致、保留原回执与并列择优语义、旧 PLAN-1 保留并以其替代关系指向本计划，均按用户裁决执行。
