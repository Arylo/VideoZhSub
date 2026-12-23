# PLAN-1 新增受控的远端按行删除接口

- 制定时间：2026-12-23T01:02:18+08:00
- Git 基线：intergration/v0.2.0@077836（tree 380016）
- 工作区：干净
- 替代计划：无

## 目标与依据

### 目标

为 videosub-cf 增加一个受控、可重复、可验证的远端按行删除途径：调用方通过带鉴权的接口精确指定一行 `tr` 或一行 `line`，服务端在同一事务内删除目标数据，并按现有规则维护派生的 `best` 与 `rev` 账本。清理联调探针写入的 `__probe__` 数据只是这个能力的第一个使用场景，不是特例逻辑。

### 现状与依据

- 当前 videosub-cf 只有 `/sync/stat`、`/sync/pull`、`/sync/push` 三个同步接口，没有删除入口；`/sync/*` 统一使用现有 Bearer token 鉴权。
- 探针数据当前只能在 D1 上手工执行 SQL。工单评论里的应急 SQL 同时删除 `tr`、`best` 和 `rev` 行，但删除 `rev` 会让已经持有该 `localRev` 的客户端在下次 `stat` 时收到 `400 unknown rev`，破坏同步游标；这不是可推广的清理方式。
- `best` 是 `tr` 的派生行：只从评分合法的 `tr` 中按固定顺序选胜者；`push` 在同一个 D1 batch 中完成 `tr`、`best` 和 `rev` 写入，`pull` 只返回当前仍指向该 rev 的行，旧 rev 允许为空。
- VZS-6 的范围是受控清理途径及其连带记录处理与验证，不包含通用管理后台、鉴权体系改造，也不包含整表清空或整库重置。

### 方案选择

采用新接口 `POST /sync/delete`，不采用文档化手工 SQL 作为正式方案。理由：删除需要同时完成条件删除、`best` 重算或移除、必要的 `best` 新 rev 写入，手写多段 SQL 容易漏步或与 `push` 的选优规则漂移，且删除 `rev` 会破坏客户端游标；接口可以复用现有事务批次模式、集中维护不变量并用集成测试覆盖。应急时仍可由有权限的运维直接操作 D1，但不把手工 SQL 作为常规清理流程写入文档。

## 详细方案

### 1. 接口契约

- 路由：`POST /sync/delete`，挂在现有 `/sync/*` 鉴权中间件下，复用 `jsonBody` 校验和统一响应信封 `{status, message, data}`。
- 一次请求只删除一行目标，不支持批量、通配符、按条件删除或清空表。
- 支持两种请求：

```json
{
  "table": "tr",
  "modelId": "01M9YH80XZJJWBWZEKS8DS562B",
  "lineId": "01M9YH80XZJJWBWZEKS8DS562C"
}
```

```json
{
  "table": "line",
  "lineId": "01M9YH80XZJJWBWZEKS8DS562C"
}
```

- 请求字段校验：
  - `table` 只接受 `tr` 和 `line`；`best`、`model`、`rev` 及其他值返回 `400`，错误信息为 `table: expected line or tr`。
  - `lineId` 必须是非空字符串，否则返回 `400`，错误信息为 `lineId: expected non-empty string`。
  - `tr` 必须携带非空字符串 `modelId`，否则返回 `400`，错误信息为 `modelId: expected non-empty string`。
  - `line` 不接受 `modelId`；携带时返回 `400`，错误信息为 `modelId is only valid for tr`。
  - 非 JSON 对象、缺少 body、非法 JSON 沿用现有 `jsonBody` 行为；缺少或无效 token 沿用现有 `401`。
- 成功响应固定为 `200`，幂等：目标行本来就不存在时不报 `404`，返回 `deleted: false`，不产生新 rev，不改变其他数据（数据库处于正常一致状态时）。`deleted` 表示本次请求是否真正删除了目标行；重复调用同一请求第二次返回 `deleted: false`。

```json
{
  "status": 200,
  "message": "ok",
  "data": {
    "table": "tr",
    "lineId": "01M9YH80XZJJWBWZEKS8DS562C",
    "modelId": "01M9YH80XZJJWBWZEKS8DS562B",
    "deleted": true,
    "newBestRev": "01MA4E00000000000000000000"
  }
}
```

- `data` 字段约定：
  - `table`、`lineId` 回显请求值；`tr` 额外回显 `modelId`，`line` 不含 `modelId`。
  - `deleted` 见上。
  - `newBestRev`：本次批处理因 `tr` 删除后重算 `best` 而新建的 `best` rev；没有新建时为 `null`。`line` 删除始终为 `null`。该值只用于确认和追踪，客户端仍通过正常的 `stat`/`pull` 获取新 `best`。

### 2. 删除语义与 `best` 重算

#### 删除 `tr`

- 目标键是 `(line_id, model_id)`，只删除这一条译文行；不删除所属的 `line`，不影响该行其他模型的 `tr`。
- 在同一批次内、删除目标之后，针对该 `line_id` 重算 `best`，选优规则必须与 `push` 完全一致，并复用同一份实现，避免两处漂移：
  - 只考虑剩余 `tr` 中 `typeof(score) IN ('integer', 'real')` 且分数在 0 到 100 之间的行；历史 `NULL` 分数和非数字分数不参与。
  - 排序：`score` 降序，`updated_at` 降序，平分时保留当前 `best` 的 `model_id`，再按 `model_id` 升序。
- 重算后的 `best` 处理：
  - 胜者与当前 `best` 完全相同：不更新 `best`，不创建新的 `best` rev。
  - 胜者存在且与当前 `best` 任一业务字段不同：把 `best` 更新为胜者内容，`best.rev` 设为本次新分配的 `best` 候选 ULID；只有确实有 `best` 行落在这个候选 rev 上时，才在同一批次插入 `rev` 行，`source = best`，`created_at = Date.now()` 的整数毫秒。沿用 `push` 的“实际变化才更新”条件。
  - 剩余没有任何合法评分的 `tr`：删除该 `line_id` 的 `best` 行；不创建新的 `best` rev，旧 `best` rev 行保持不动。
- 删除一条本来就不是 `best` 的 `tr` 时，`best` 及其 rev、其他 `rev` 都不应变化，也不应产生新的 `best` rev。

#### 删除 `line`

- 删除指定的 `line` 行，并连带删除该 `line_id` 下所有模型的 `tr` 行和 `best` 行；不删除其他 `line_id` 的数据。
- 不重算 `best`，不创建新的 `line`、`tr` 或 `best` rev。
- `model` 行是服务端维护的模型目录，不允许通过本接口删除；`best` 只能由 `tr` 重算或 `line` 级联删除，不能直接指定删除；`rev` 行永远不通过本接口删除。

#### 事务与并发

- 一次删除的所有写操作放在同一个 D1 `db.batch` 中：目标行删除、`best` upsert 或删除、必要时新 `best` rev 插入、读回结果一起提交或一起回滚。
- 批内语句直接基于当前数据库内容执行，不依赖“先读胜者、再按读到的结果写”的应用层分支；这样并发 `push` 或删除在同一行上发生时，各自批次按 D1 串行提交，后提交的批次会基于已提交的 `tr` 重新计算 `best`，不会用过期快照覆盖新结果。复用 `push` 的 SQL 形态实现这一点。
- `deleted` 优先由 `DELETE ... RETURNING` 的返回结果判断；若实现采用等价读回，须保证多语句同一批次。

### 3. `rev` 账本处理与客户端影响

这是本方案的关键决定：**只删除数据行，不删除或改写任何既有 `rev` 行，也不复用旧的 rev 编号。**

- 所有既有 `rev` 行原样保留，包括探针数据的 `tr` rev 与 `best` rev。目标数据删除后，它们可能变成“没有任何数据行指向”的空 rev；按现有契约，旧 rev 本来就可能为空。
- 不删除 `rev` 的理由：`stat` 要求 `localRev` 是服务端该流已经存在的合法 rev，否则返回 `400 unknown rev`。客户端本地保存可能已经拉取过的 `localRev`，如果服务端物理删除该 rev，这些客户端下次同步会失败。保留空 rev 让旧游标继续有效，`stat` 能正常返回下一条 rev，`pull` 该旧 rev 只返回剩余仍指向它的行或空数组。工单评论里的应急 SQL 不再作为推荐清理步骤，文档中要明确不要删除 `rev` 行。
- 被删除的 `tr` 不产生“删除 rev”：当前 `pull` 语义只返回当前仍指向该 rev 的行，没有墓碑记录，所以删除本身不需要也不能通过新 rev 表达。结果是：已经拉取过该 `tr` 的客户端本地仍保留旧副本，远端删除不会同步到本地；尚未拉取的客户端以后不会看到它。这是现有“删除不同步”契约的延续，不在本单实现客户端删除传播。
- 如果删除当前 `best` 后由另一条合法 `tr` 接任，新 `best` 行使用新分配的 `best` rev，并在同一事务插入该 rev 行；客户端按正常 `stat(best)`/`pull(best)` 拉取即可更新 `best`。如果删除后没有合法候选，`best` 行被删除且不新建 rev，旧 `best` rev 变为空；已经拉取过旧 `best` 的客户端本地不会自动删除该 `best`，文档要说明这一限制。
- `rev` 账本一致性约束：数据行的 `rev` 始终指向存在的 `rev` 行；每个新建的 `best` rev 只对应本次实际更新的 `best` 行；不修改 `rev.id` 自增顺序、不修改任何既有 rev 的 `source`/`created_at`/`rev` 值；新 rev 的 `created_at` 仍是服务端整数毫秒，ULID 由服务端新生成且与已有值不重复。
- 删除 `line` 时同理：其 `line`、各模型 `tr`、`best` 的旧 rev 行全部保留，可能变为空 rev；不新建任何 rev，客户端已拉取的本地数据保留，文档明确说明。

### 4. 代码与文档改动范围

- `videosub-cf/src/services/best.ts`（新文件，或等价共享模块）：从 `push.ts` 抽出 `bestUpsert` 及合法分数判断，供 `push` 与删除共用；`push.ts` 行为不变，原有 `push` 测试全部通过。
- `videosub-cf/src/services/delete.ts`（新文件）：实现删除请求的解析与校验（`parseDeleteRequest` 或等价函数）、`deleteRow` 服务：组装并执行 D1 batch，返回 `deleted` 与 `newBestRev`。
- `videosub-cf/src/controllers/sync.ts`：新增 `deleteController`，沿用 `c.req.valid("json")` 与统一信封返回。
- `videosub-cf/src/index.ts`：在 `/sync/push` 后注册 `app.post("/sync/delete", jsonBody, deleteController)`；路由仍在 `app.use("/sync/*", auth)` 之下。
- `videosub-cf/README.md`：
  - 在接口章节新增 `POST /sync/delete`，写清鉴权、两种请求、校验错误、响应字段、幂等、事务范围、示例（包括清理探针行的调用方式）。
  - 更新数据模型与流说明：`best` 是派生行；`tr`/`line` 可显式删除；删除只保留空 rev、不删除 rev；删除不同步到本地；`best` 接任时的新 rev 与 `best` 被删除的旧 rev 行为。
  - 更新“全部路由”和实现说明中的路由清单，补上 `/sync/delete`；不改变 `stat`/`pull`/`push` 的现有契约描述。
  - 文档只描述接口职责、行为与限制，不写实现过程或本次修复叙事。
- 不修改 `videosub` 客户端代码，不新增迁移、不改表结构、不新增依赖，不修改 `line`/`tr` 的业务字段或 `push` 的受理规则。
- 实现完成时按里程碑更新日志规则维护当时目标版本对应的 `docs/milestones/版本目录/CHANGELOG.md`；若实施前仍未给本单设定目标版本，先按流程确认目标版本，不直接写根目录 `CHANGELOG.md`，也不把更新日志内容写进工单评论。

### 5. 测试设计

在 `videosub-cf/test/server.test.ts` 增加 `/sync/delete` 的 HTTP 集成测试，复用现有初始化、token 与数据构造工具，并覆盖以下场景：

1. 鉴权与校验：无 token、错误 token 返回 `401`，不删除数据；`table` 为 `best`/`model`/`rev`/未知值、缺 `lineId`、空 `lineId`、`tr` 缺 `modelId`、`line` 携带 `modelId`、非对象 body 均返回 `400`，数据库各表与 rev 数量不变。
2. 删除非 `best` 的 `tr`：目标 `tr` 被删；`best` 行、`best.rev` 与 rev 表均不变；响应 `deleted: true, newBestRev: null`；所属 `line` 与其他模型的 `tr` 不变。
3. 删除当前 `best` 的 `tr` 且存在其他合法候选：服务端按与 `push` 相同的规则选出胜者并更新 `best`；新 `best.rev` 是新的 ULID，`rev` 表新增一条 `source = best`、`created_at` 为整数毫秒的记录；响应 `newBestRev` 等于该新 rev；`pull(best, newBestRev)` 返回新 `best`，旧 `best` rev 行仍在，`stat(best, 旧 best rev)` 正常推进而不是报 `unknown rev`。
4. `best` 选优规则边界：删除后按 `score` 降序、`updated_at` 降序、同分时当前 `best` 保留（若其候选已删则按 `updated_at`/`model_id` 排序）、`model_id` 升序选出接任者；剩余 `tr` 中 `NULL` 分数或非法分数不参与；验证接任者与 `push` 同分同时间的规则一致。
5. 删除最后一个合法 `tr`：即使该行还残留 `NULL` 分数或非法分数的历史 `tr`，`best` 也被删除；不新增任何 rev 行；旧 `tr`/`best` rev 行仍在；响应 `deleted: true, newBestRev: null`；`pull` 旧 rev 返回剩余行或空，不报错。
6. 幂等与不存在：重复调用同一删除请求第二次返回 `deleted: false`，数据与 rev 不再变化；删除不存在的 `tr` 返回 `deleted: false, newBestRev: null`，不新增 rev；删除不存在的 `line` 同理。
7. 删除 `line` 级联：准备两条 `line`，目标 line 下有两个模型的 `tr` 和 `best`；删除后目标 `line`、其所有 `tr`、其 `best` 消失，其他 line 的 `line`/`tr`/`best` 与 rev 行完全保留；目标相关旧 rev 行仍在且没有新增 rev；`stat`/`pull` 用旧 `localRev` 不报 `unknown rev`；响应 `deleted: true, newBestRev: null`。只有 `line` 没有 `tr`/`best` 时也能删除该 `line`。
8. rev 不变量：所有用例结束后检查既有 rev 行未被删除或改写（`rev`、`source`、`created_at` 不变）；只有实际更新 `best` 的删除才新增一条 `best` rev；`tr` 删除本身不新增 `tr` rev；所有数据行的 `rev` 都能在 rev 表中找到；新 rev 的 ULID 不重复。
9. 回归：原有 `/sync/stat`、`/sync/pull`、`/sync/push` 测试全部保持通过，尤其 `push` 仍按原规则重算 `best` 与创建 rev。

## 实施步骤

1. 先从 `push.ts` 抽出共享的 `best` 选优/upsert 逻辑（含合法分数条件），不改行为；运行现有测试确认重构无回归。
2. 在 `src/services/delete.ts` 实现请求解析、`tr`/`line` 删除及事务批次；在控制器和 `index.ts` 注册 `POST /sync/delete`。
3. 在 `videosub-cf/test/server.test.ts` 增加上述集成测试，逐一核对删除结果、`best` 重算、rev 保留/新增和错误响应。
4. 更新 `videosub-cf/README.md` 的接口、数据模型和限制说明，补充用 `POST /sync/delete` 清理指定探针行的示例，并明确不要手工删除 rev 行。
5. 按里程碑规则更新对应版本的 `docs/milestones/版本目录/CHANGELOG.md`（若已设定目标版本）；未设定时先确认目标版本，不写根目录 `CHANGELOG.md`，不把更新日志写进工单评论。
6. 运行验证：在 `videosub-cf` 工作区运行 `npm test`、`npm run lint`（或从仓库根运行 `npm test -w videosub-cf`、`npm run lint -w videosub-cf`），并运行仓库的 `ticket.py check`、`milestone.py check`；核对没有迁移或依赖变更。
7. 真实远端部署与清理 `__probe__` 探针数据的操作单列在实现验收之后，需另行获得确认：只有部署新 Worker 并确认生产 D1 目标后，才调用新接口清理实际数据；本单的本地测试不依赖也不修改生产数据。

## 详细验收标准

1. **接口可用且受控**：`POST /sync/delete` 在现有 Bearer 鉴权下工作，支持 `table = tr`（带 `modelId`、`lineId`）与 `table = line`（带 `lineId`）；`best`、`model`、`rev` 不可直接删除；无批量、通配符或整表清空能力；非法输入返回 `400` 且无任何写入；未鉴权返回 `401` 且无任何写入。
2. **精确删除**：删除 `tr` 只删指定 `(line_id, model_id)`，不影响同 line 的其他模型或所属 line；删除 `line` 只删指定 line 及其全部 `tr`、`best`，不影响其他 line；不存在的目标返回 `200` 且 `deleted: false`；重复请求第二次无副作用。
3. **`best` 正确**：删除 `tr` 后 `best` 与 `push` 使用同一套合法分数与排序规则重算；胜者变化时更新 `best` 并生成新的 `best` rev，胜者不变或删除的是非 best 行时不更新；无合法候选时删除 `best`；删除 `line` 时级联删除 `best`。
4. **`rev` 账本一致**：既有 rev 行一条不删、内容不改；不新建 `tr`/`line` 删除 rev；只有实际产生新 `best` 行时才在同一事务插入新的 `best` rev；所有新 rev 是合法且不重复的 ULID，`source` 与 `created_at` 正确；所有数据行引用的 rev 都存在。
5. **旧游标兼容**：删除后用旧 `localRev` 调 `stat` 不报 `unknown rev`，能够推进到下一条 rev；用旧 rev 调 `pull` 返回剩余指向该 rev 的行或 `rows: []`，绝不返回已删除的目标行；文档明确说明已拉取客户端本地保留副本、远端删除不同步。
6. **测试与文档**：`videosub-cf` 的测试、lint、类型检查全部通过；新增测试覆盖鉴权、校验、`tr` 删除的三种 `best` 结果、选优边界、幂等、`line` 级联、rev 保留与客户端游标；`README.md` 与实际接口一致并包含可直接照着调用的 `curl` 示例；没有新增迁移或依赖，原有同步接口行为不变。

## 风险与恢复方式

- **误删不可恢复**：接口是硬删除，不保存历史行，也不提供撤销接口；删除远端数据前必须确认 `table`、`lineId`，`tr` 还要确认 `modelId`。生产清理前按运维流程备份或确认可用的 D1 时间点恢复手段；本方案不增加自动备份功能。
- **已拉取客户端不会自动删除**：由于现有 `pull` 没有墓碑，已同步到本地的 `tr`/`line`/`best` 不会因远端删除而消失；如需清理本地旧行，属于客户端本地数据清理，需另行处理，不在本接口范围内。文档必须写明这一限制，避免误以为删除会全端同步。
- **旧 SQL 风险**：不要执行会删除 `rev` 行的应急 SQL，否则已有客户端的 `localRev` 会失效。文档和工单交接中明确推荐接口流程，并说明保留空 rev 的原因。
- **并发与部分写入**：所有变更使用单一批次事务；若批次失败由 D1 回滚，不产生只删 `tr` 未更新 `best` 或只写新 `best` 未写 rev 的中间状态。并发写同一行时由后提交批次按当前 `tr` 重算 `best`；测试覆盖单请求路径，实际并发风险由 SQL 语句形态与 D1 批次事务保证。
- **回滚**：本方案不改 schema、不新增迁移；回退代码或部署旧版本 Worker 即可撤回接口。已经删除的远端数据不会因回滚恢复；已保留的空 rev 行无害。若上线后发现问题，先停止调用删除接口并回退 Worker，生产数据恢复依赖事前备份或 D1 时间点恢复。
- **部署与生产操作风险**：本计划不自动部署、不自动执行生产 D1 删除。部署新 Worker、用新接口清理 `__probe__` 探针数据都必须单独确认；未部署前本地测试只验证 Worker 代码与行为，不触碰远端数据。

## 待确认事项

1. **接口方案与支持范围**：确认采用 `POST /sync/delete`（推荐），并同时支持删除一行 `tr` 与一行 `line`（`line` 级联其 `tr`、`best`）。如果只想先覆盖探针的 `tr` 清理，可以缩为仅 `tr`；不过同时支持 `line` 更完整，且不会增加独立的后台或批量能力。
2. **`rev` 保留策略**：确认保留既有 `rev` 行、允许其成为空 rev，不物理删除；新 `best` 接任时新增 `best` rev，`best` 被删除时不新建 rev。这是为了避免旧 `localRev` 失效，与工单评论里“连带删除两条 rev 记录”的临时 SQL 不同；若要求物理删除 rev，必须先设计客户端兼容或确认目标 rev 从未被任何客户端拉取，不建议作为通用方案。
3. **真实线上清理时机**：实现与本地验证完成后，是否另行安排部署新 Worker 并清理生产 D1 中的 `__probe__` 数据？这需要部署和修改远端数据的单独确认，不包含在本次代码实现自动执行范围内。
