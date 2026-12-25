# PLAN-7 D1 每日配额耗尽时的错误语义与客户端停手

- 制定时间：2026-12-26T03:26:56+08:00
- Git 基线：intergration/v0.2.0@1de5a4（tree c2a3db）
- 工作区：未提交修改 5 项（HEAD tree 不包含）
- 替代计划：[PLAN-6](PLAN-6.md)

## 目标与依据

依据 VZS-5 工单：D1 免费版每日写入配额耗尽后，Worker 把 D1 异常兜成 500 `internal_error`；客户端把它当瞬时 5xx，同一页再试 2 次（共 3 次尝试、间隔 0.5s 与 1.5s）后只得到「部分失败，本地待推编号保留为空」，用户不知道原因。本计划把这类失败变成可识别的终态：Worker 返回固定错误契约，客户端在传输层一次识别、当轮停手并给出可读的重置与续传提示。

依据（2026-12-26 核对 Cloudflare 官方文档与社区证据）：

- Workers Free 的 D1 额度是账户级：`rows written` 100,000/天、`rows read` 5,000,000/天，每天 UTC 00:00（北京时间 08:00）重置；写入按被 `INSERT`/`UPDATE`/`DELETE` 写到的行计，更新索引列也额外计行。一次 250 行 `tr` push 会连带写 `best`、`rev`，实际 rows written 高于待推行数。Paid 计划无每日硬停，月含 50M rows written 后超额计费。来源：<https://developers.cloudflare.com/d1/platform/pricing/>。
- 免费版触达每日读/写限额后，D1 无法再执行查询并返回错误；2026-09-01 起耗尽后所有 D1 查询都失败直到 UTC 午夜，因此读配额耗尽也会在 push 时出现。来源：Pricing FAQ、<https://developers.cloudflare.com/d1/observability/debug-d1/>、<https://developers.cloudflare.com/changelog/post/2026-09-01-d1-free-tier-limit-enforcement/>。
- 官方错误原文：`D1_ERROR: Your account has exceeded D1's free tier daily row write limit. Upgrade to a paid plan or wait until tomorrow (midnight UTC) to continue. See https://developers.cloudflare.com/d1/platform/limits/ for more details.`（读配额为 `daily row read limit`）。工作线程绑定抛普通 `Error`，没有 `code`、`status`、`reset_at`；`workerd` 用 `new Error("D1_ERROR: " + firstResult.error, { cause: new Error(firstResult.error) })` 包装。D1 的 `7500` 是通用错误码（也可能是平台失败或 `SQLITE_AUTH`），不是配额专属；`overloaded`、超时、`SQLITE_BUSY`、约束失败、存储上限等都不是当日配额。来源：Debug D1 错误表、Cloudflare 社区记录与 `workerd` 源码（调研报告已附逐条 URL）。
- D1 batch 在单个 SQLite 事务里顺序执行并一起提交，任一语句失败或不能提交时整批都不生效。超时或 5xx 不保证回滚，写入只能用幂等逻辑重试；失败/回滚是否计配额官方未说明，本方案不依赖这一点。

现状与约束：

- Worker：`videosub-cf/src/index.ts` 的 `onError` 只识别 `HTTPException`、`BadRequest`、`NotFound`，其余统一 `console.error` 并返回 `500 {status, message:"internal_error", data:null}`。`push.ts` 的 `pushInBatches` 每 250 行（`MAX_PUSH_ROWS`）一个 D1 batch、每批独立 rev；一个请求超过 250 行但不超过 1000 行会被顺序拆批，后批失败时前批已提交、不回滚，整个请求抛错、不返回部分回执。
- 客户端：`videosub/services/remote.py` 的 `_post` 对 4xx 直接抛 `RemoteError`、对 5xx/超时/断网重试；`_body_hint` 读错误响应体并截 120 字符带进错误信息。`videosub/pipelines/sync_remote.py` 的 `_stop` 用 `transport_ok=False`、`push_failed=True` 挡住本轮后续推送、收尾与冲突修复；本地翻译和后续视频子进程继续。`_reset` 在 `startup`/`attach` 里恢复运行期标志。
- 默认 `PUSH_CHUNK=250` 等于 Worker 的单批上限，一次 HTTP push 就是一个 D1 batch/事务。配置调大 `ZHSUB_SYNC_PUSH_CHUNK`（协议上限仍是 `CHUNK=1000`）或直接调 API 时，一个请求才可能包含多个批次。
- 恢复已有基础：`_walk` 只把 `origin='pull'` 的本地游标当已认领版本；下一轮 `startup` 会发现并拉取已提交但本机未收到回执的 rev；对之后未被本地改动的行写回本地 `rev` 后，待推集合只剩未提交的尾批，若这些行之后又被本地改动（保存/补分按现有规则清空 rev 且本地版本更优或更新），`apply_pull` 会保留本地版本，它们会作为新版本再次进入待推。协议层重复提交已提交行返回 `unchanged` 与原 rev。连接/凭据/版本策略不变。

目标：只对 D1 免费版每日读/写配额失败做被动识别；Worker 给出稳定的 429 + 机器可读 code；Python 在 `_post` 恰好请求一次、零等待地识别，本轮停手；取得锁之后，启动同步、提前推送、冲突修复、收尾四条路径都在持有 `sync_lock` 时完成停手状态首次置位；提示说清重置时间与如何续传（用 `python cli/sync.py`，若原次使用非默认模型或数据库则带相同的参数范围），首次识别后立即给出同一段完整提示一次，主程序正常收尾、零目标早退以及 CLI 的两种收尾出口只作幂等兜底不重复；保留单批原子性、幂等性、非配额错误语义与现有退出码。

不做：主动计数或用 KV/DO/D1 计数器预防配额；Analytics/GraphQL 预检；改套餐或额度；自动等待到午夜、定时重试或自动续跑；修改写入行数、批大小、分页默认值或合并写入；清理待推行、标记 rejected、改持久状态/游标；新增迁移、环境变量、依赖或常驻状态机；改变非配额错误的 500/重试行为与主流程退出码。

## 详细方案

### 1. 对外错误契约

配额错误统一返回 HTTP 429，响应头不新增 `Retry-After` 或自定义重置字段（原始异常没有重置时间；按 UTC 日界计算即可，避免客户端时钟误判）。响应体沿用现有信封并固定键顺序 `status`、`message`、`code`、`data`，压缩 JSON（无空格）：

- 写配额（message 84 字符、完整 body 156 字节）：
  `{"status":429,"message":"D1 free tier daily row write limit reached; resets at 00:00 UTC (08:00 Beijing time)","code":"d1_daily_quota_exceeded","data":null}`
- 读配额（message 83 字符、完整 body 155 字节）：同上，仅把 `write` 换成 `read`。
- 两种配额共用 `code = "d1_daily_quota_exceeded"`；客户端依赖 `status=429` 与 `code`，不解析 `message` 判断是否为配额，`message` 只用于展示读写类型与摘要。
- 所有经过 Worker `onError` 的 D1 每日配额异常都按此返回，不限于 `/sync/push`：`/sync/stat`、`/sync/pull` 同样可能先撞上读配额或已有的当日限额。校验失败 400、鉴权 401/403、未找到 404、其他未处理异常 500 `internal_error` 的响应保持原样。
- 兼容：旧客户端收到 429 按普通 4xx 立即抛 `RemoteError`（不重试），日志能看到 120 字符内的 message；新客户端遇到旧 Worker 的 500 仍按原逻辑最多尝试 3 次（首次 + 2 次重试）后走通用失败，不误报配额。任一侧可独立回滚。

### 2. Worker：错误分类器与全局处理

- 新增 `videosub-cf/src/utils/d1-quota.ts`：
  - 导出 `type D1Quota = "read" | "write"` 与纯函数 `classifyD1Quota(error: unknown): D1Quota | null`，不读全局状态、不依赖 Hono。
  - 沿 `cause` 链最多 4 层，`Set` 防环；遍历时只额外读取每个节点的对象类型与自身 `cause` 引用，`message` 仅在其为字符串时读取和使用；不读取 `name`、`code`、`stack`、请求参数等其它属性。非对象或缺少字符串 `message` 的节点安全跳过。
  - 候选节点：`message.trim()` 以 `D1_ERROR:` 开头，或该节点是没有进一步 `cause` 的末端节点。对候选节点匹配 `/^(?:D1_ERROR:\s*)?Your account has exceeded D1's free tier daily row (read|write) limit\./i`，按其 read/write 返回；不读 `e.name`/`e.code`，不匹配 `7500`、`overloaded`、`timeout`、`SQLITE_BUSY`、存储上限或一般 `D1_ERROR` 文本。
  - 这样既识别绑定错误（顶层 `D1_ERROR:` 带 `cause`）与旧形态的 `cause.message`，也跳过 `DrizzleQueryError` 的外层包装：其 message 形如 `Failed query: ...\nparams: ...`、自身带 `cause`，即使参数值里含配额短语也不匹配；真正原因在 `cause` 链中的 `D1_ERROR:` 节点或末端节点命中。测试须覆盖「外层含配额短语但 cause 是 overloaded」的负例。
  - 导出 `quotaPayload(kind: D1Quota)` 生成第 1 节的对象（固定键顺序），避免路由重复拼装。
- 新增或抽出 `videosub-cf/src/utils/error-handler.ts`（或 `index.ts` 内等价的可独立测试函数）承接现有 `onError` 全部分支：
  1. 保留 `HTTPException`、`BadRequest`、`NotFound` 的现有响应不变。
  2. 调用 `classifyD1Quota`；命中时 `console.warn("d1 daily quota exceeded", kind, method, path)`（只记种类、方法、路径，不回显 D1 原始文本或请求参数），返回 `c.json(quotaPayload(kind), 429)`。
  3. 其余照旧 `console.error("unhandled request error", error.name, error.message)` 并返回 500 `internal_error`。
- `videosub-cf/src/index.ts` 只把 `app.onError` 委托给该函数；不动路由、鉴权、Hono 中间件与业务服务。全局处理保证 D1 在任一同步端点抛出配额都被转换。
- 不改 `push.ts` 的分批、事务、rev 或回执逻辑；配额异常继续向上抛给 `onError`。

### 3. 客户端传输层：一次识别、零重试

- `videosub/services/remote.py`：
  - 新增 `class QuotaExceededError(RemoteError)`，带 `quota: "read" | "write" | None`（从 Worker message 的 `daily row read|write limit` 读取；拿不到则只按 code 识别、`quota=None`）与 `path`。`str(error)` 为固定可读文案：`D1 每日免费配额已用尽（写入配额）`/`（读取配额）`；未知类型为 `D1 每日免费配额已用尽`，不出现 `None`。新增异常继承 `RemoteError`，现有 `except RemoteError` 行为不变。
  - `_post` 收到 `urllib.error.HTTPError` 时先只读一次响应体（读取失败按空字节处理）；把原来的 `_body_hint` 改为基于已读原始字节解码、`strip`、换行替换为空格、截前 120 字符的纯函数（保留既有 5xx/4xx 摘要格式与 `hint` 跨尝试保留行为），再用同一份字节做结构化识别，禁止对同一响应流二次 `.read()`。
  - 仅在 `exc.code == 429` 且响应体是合法 JSON 对象、`value.get("status") == 429`、`value.get("code") == "d1_daily_quota_exceeded"` 时抛 `QuotaExceededError`；位置在 4xx 分支与任何 `time.sleep` 之前，所以只尝试 1 次、不等待、不重试。`status` 必须是数字 429；坏 JSON、HTML、缺字段、普通 429、状态码 429 但 body 是 500 等都不抛配额异常，走原 4xx 立即失败路径。
  - 500 响应即使夹带 `d1_daily_quota_exceeded` 也不识别，仍按 5xx 规则最多尝试 3 次（首次 + 2 次重试）；覆盖旧 Worker 行为与防误判。200 成功信封校验、超时、断网、坏 JSON 重试、`QuotaExceededError` 不被通用 `ValueError` 捕获等保持既有逻辑。
  - `/sync/stat`、`/sync/pull`、`/sync/push` 全走 `_post`，因此识别点只有这一处；不给三个方法分别加判断。

### 4. 同步编排、运行期状态与用户提示

- `videosub/services/memory.py`：`Memory.__init__` 增加运行期布尔 `self.quota_exceeded = False`、`self.quota_notice_shown = False`，不落库；不改表结构或迁移。
- `videosub/pipelines/sync_remote.py`：
  - 新增 `_mark_stopped(mem, exc)` 与 `_log_stop(mem, what, exc)`，替代原 `_stop`：`_mark_stopped` 只置状态——`transport_ok=False`、`push_failed=True`；若 `isinstance(exc, remote.QuotaExceededError)` 再置 `quota_exceeded=True`。`_log_stop` 先记短日志（配额为 `[同步] {what}：{exc}；本轮不再推送`，其它异常保持 `[同步] {what}失败，本轮不再推送：{type(exc).__name__}: {exc}`），再调用 `quota_notice_once(mem)`。它不要求外层锁已全部释放（例如 CLI 的外层 `sync_lock` 可能仍由同一线程持有）；停手状态已在 `_sync_guard` 释放内层锁前置位。`{exc}` 用 `QuotaExceededError.__str__`（quota 未知只显示通用句子，不打印 `None`，不直接格式化 `{exc.quota}`）；`{what}` 保留「启动同步」「推送 line」「推送 tr:<id>」「合并冲突」「收尾同步」等阶段。
  - 新增 `@contextmanager _sync_guard(mem)`：`with sync_lock(mem): try: yield; except Exception as exc: _mark_stopped(mem, exc); raise`。`startup`、`_push_pending`（供 `push_lines`/`push_trs`）、`repair_conflicts`、`finish` 的临界段都改用 `with _sync_guard(mem)`，不再各自裸用 `with sync_lock(mem)`；异常仍在 `_sync_guard` 内（即 `sync_lock(mem)` 尚未退出、锁未释放）时先由 `_mark_stopped` 置位，之后才释放锁并向外传播。`_mark_stopped` 只在这一个 guard 中调用（每个穿过 guard 的异常恰好一次）；各入口外层 `except Exception` 只调用 `_log_stop(mem, what, exc)` 并返回原失败值（`startup` 为 False，其余为 0），不得再调用 `_mark_stopped` 或按布尔值重设停手状态：若在 guard 释放锁到外层 `except` 之间，另一线程完成 `startup` 并在锁内 `_reset` 开启新一轮，旧异常会在锁外把新一轮的 `transport_ok`/`push_failed`/`quota_exceeded` 写回，甚至借新清空的 `quota_notice_shown` 再打印一次旧提示。获取 `sync_lock` 本身或进入 guard 之前的异常不会走到远端调用，外层仅记日志并返回失败，不做配额分类、不置停手状态；只有成功进入 `_sync_guard` 的临界段异常由 guard 在锁内唯一置位。`_push_pending` 与 `finish` 现有的锁内复查保留；为 `repair_conflicts` 新增取得锁后的 `transport_ok/push_failed` 复查，再调用 `_repair`；`finish` 失败时不拉 best、不结算 rejects；`startup` 的 `_reset` 也在 guard 内执行。
  - 现有 `videosub/tests/test_sync.py` 的 `FakeApi` 会把 `sync_remote.remote` 整块替换，且当前只暴露 `RemoteError = remote.RemoteError`；为它补上 `QuotaExceededError = remote.QuotaExceededError`（同法引用真实类），否则 `_mark_stopped` 对既有失败的 `RemoteError` 做 `isinstance(..., remote.QuotaExceededError)` 会触发 `AttributeError`。不得靠删掉类型判断绕过。
  - `_reset` 在同一把模块级提示锁下把 `quota_exceeded=False`、`quota_notice_shown=False`（`_reset` 本身位于 guard 持有的 `sync_lock` 内）；它只在 `startup` 开始新一轮或 `attach` 调用；同轮后续页面/模型/视频不重置，跨午夜不自动恢复。
  - 单一口径 `quota_notice() -> str`（纯字符串常量拼装）：`D1 每日免费配额已用尽（写入或读取配额）。\n本轮同步已停止；已有本地翻译不受影响，未同步的数据保留在本机，已成功写回、且本轮未再被本地改动的行不重传；之后本地新版本会按既有规则再次同步。\n免费配额在 UTC 00:00（北京时间 08:00）重置。重置后请运行 python cli/sync.py 续传；默认同步本机已安装的翻译引擎；若原次使用了 --fast、--engines 等非默认模型范围，请用 --model 指定对应模型（或用 --all-models 同步全部翻译模型）；若原次通过 --db 指定数据库，请带上相同的 --db；若原次通过 ZHSUB_HOME 切换了数据库，请在相同的 ZHSUB_HOME 下运行。仅重跑主程序在视频全部已完成或被跳过（如 --skip-done）时不会补推待推译文。程序不会自动等待或重试。` 具体读写类型由异常/简短日志给出，完整提示用通用读写措辞。`--db` 只属于 `cli/sync.py` 等命令行工具，主程序 `zhsub.py` 没有 `--db`，主程序的库位置来自默认路径/`ZHSUB_HOME`。`cli/sync.py` 不带模型或数据库参数时同步 `models_db.translate_engines()` 返回的本机可用翻译引擎（即标准模式范围）与本机默认库；同步 CLI 不提供 `--fast`/`--engines`，原次用了这两个选项时按提示用 `--model` 列出对应模型或直接按默认范围同步。「已有本地翻译不受影响」只说明配额不会中断本地翻译流程，不声称当前入口正在翻译：主流程正常有目标时照常翻译；`cli/sync.py` 只做同步，`targets=()` 零目标早退不会启动翻译或子进程。
  - 新增 `quota_notice_once(mem: Memory | None) -> None`：用模块级 `threading.Lock`（只保护这段判断、置位和 `log`，不包裹网络或获取同步锁）串行化：仅当 `mem` 非空、`mem.quota_exceeded` 为真且 `mem.quota_notice_shown` 为假时，先把 `quota_notice_shown=True`，再 `log(quota_notice())`；否则不输出。首次配额失败时由 `_log_stop` 紧接失败立即调用（用户无需等本轮翻译或收尾即可看到完整提示；不要求外层锁已全部释放，停手状态已在释放内层锁前置位）；主流程与 CLI 的收尾出口也调用同一个幂等函数作兜底。其它异常不输出配额提示。`quota_notice()` 自身不改状态。
  - 不做任何按当前时间自动续跑或定时重置：`quota_exceeded` 与 `quota_notice_shown` 只由下一次用户启动的 `startup`/`attach` 或新进程的 `_reset` 清零；即使运行跨过 UTC 00:00，本轮仍保持停手，直到用户重新运行。
- 输出层（仅提示与幂等兜底，不改控制流/退出码，不变更待推数据）：
  - `videosub/pipelines/main.py`：在 `run()` 的两个结束出口调用同一幂等入口——若 `_mem is not None` 就调用 `sync_remote.quota_notice_once(_mem)`：① `targets` 为空、打印「没有需要处理的视频（已跳过 … 个）。」之后、提前 `return 0` 之前；② 正常循环结束、打印「完成: 成功 … / 失败 … …」汇总之后、`return 0/2` 之前。首次失败时已立即输出过则不重复；若标志已置但尚未输出则在此补一次。仍只按视频成功/失败返回 0 或 2；翻译与子进程继续运行。不能只覆盖正常完成路径。使用 `log`，不用 `print`。
  - `cli/sync.py`：`started` 为假时现有短日志后、`return 1` 前调用 `sync_remote.quota_notice_once(mem)` 兜底；最终汇总行按 `failed` 选择后缀——`mem.quota_exceeded` 为真时用 `（D1 配额用尽，见上方提示）`，非配额失败仍用原 `（部分失败，本地待推编号保留为空）`，无失败不追加后缀；随后在 `return 1 if failed else 0` 之前再调用 `sync_remote.quota_notice_once(mem)` 兜底。配额失败时 `_log_stop` 已在汇总前立即输出完整提示，「见上方提示」与输出顺序一致。外层异常兜底与非配额路径不变。
  - 提示去重：`quota_notice_once` 用模块级 `threading.Lock` 原子完成「检查条件→置 `quota_notice_shown=True`→输出」，同进程多线程同时调用也最多输出一次；该锁不反向获取 `sync_lock`。`_log_stop` 首次失败时立即完整输出一次并置 `quota_notice_shown`；收尾出口调用同一函数只补漏不重复；`quota_notice_shown` 随 `_reset` 在下一轮清零，所以下一轮再次耗尽会再次提示。

### 5. 部分成功、重跑与幂等（沿用现有机制，不改数据逻辑）

- 默认 250 行时一次请求 = 一个 D1 batch 事务：当前批失败则 tr、best、该批 rev 全都不生效，之前成功批次已完整提交。请求超 250 行被 Worker 拆成多批时，可能前批提交成功、后批撞配额：Worker 返回 429、不带 results；客户端因此对本次请求所有行都不写回 rev，本地这些行仍 rev 为空、保持待推。
- 重置后用户重跑：`startup` 的 `_walk` 逐表 `stat` 发现已经提交的 R1，因 `has_rev` 为假先 `pull` 该 rev 和对应 best。对写回后本轮未再被本地改动的行，`apply_pull(record=True)` 把本机行的 `rev` 更新为 R1，待推查询只取 `rev` 为 NULL 的行，所以只推未提交尾批；重复提交已提交行也返回 `unchanged` 与原 rev，不产生重复数据。若本机行在写回后又被本地实质改动（保存新译文或补分等按现有规则清空 rev），且本地版本满足 `apply_pull` 的保护条件（本地分数更高，或同分时 updated_at 更晚，见 `memory.py:620-625`），R1 不会覆盖本地版本，该行会作为待推行在重跑时按既有规则收敛为 `unchanged`、新 rev 或冲突回执；不会仅因写回过一次就永久不再同步。待推行原地保留，不清空、不标 rejected。
- 回执语义保持原样：`rejected` 不写回编号、`sync_deferred` 只是运行期集合；本轮 `finish` 按现有 `RejectRun.settle()` 规则处理拒收：`invalid_source` 的 line 及关联行、`invalid_translation` 的 tr 会被清理，只有未被 `settle` 清理且仍待推的行（例如中途配额停手未走到 `finish`，或 `invalid_score` 补分后）才会在下一轮重新进入推送并按现有字段状态再次判定；冲突回执行也不写回编号并保留原有重推/修冲突逻辑。配额提示中的「已成功写回、且本轮未再被本地改动的行不重传；之后本地新版本会按既有规则再次同步」只指 `written`/`unchanged` 后已成功写回编号、且该轮之后未被本地改动的行，不指拒收或冲突回执，也不排除本地之后又改动时作为新版本重新同步。
- 达成该恢复不需要新代码；用新增的 Worker 级多批失败用例锁定「首批真实提交、次批配额错误返回 429 且无 results」，再用 Python 流程测试锁定跨表 pull 认领与续传，并补一条已写回行本地改分/改文本后 rev 清空、重跑再推并按现有规则收敛的用例（见验收）。文档说明部分成功后重跑幂等，不要求用户手工清库。

### 6. 文档与契约同步

- `videosub/docs/sync.md`：补「配额耗尽」一节的客户端流程与失败处理说明——客户端如何识别配额错误、为何一次即停、本轮停手范围（已有本地翻译不受影响；CLI 与零目标早退不会启动翻译）、首次识别立即完整提示一次与收尾只幂等兜底的时机、重置后如何手动续传（只指引 `python cli/sync.py`；默认同步本机已安装的翻译引擎，原次使用 `--fast`/`--engines` 等非默认模型范围时用 `--model` 指定对应模型或按默认范围，原次通过 `--db` 指定数据库时带相同参数，原次通过 `ZHSUB_HOME` 切换数据库时在相同环境变量下运行；并说明视频全部已完成或被 `--skip-done` 跳过时，仅重跑主程序不会补推已有待推 tr；已写回后本轮未再被本地改动的行不重传、之后本地新版本仍会按既有规则再次同步）、部分成功后的重跑语义。重置时间/额度、错误契约、状态码、响应字段与响应头只链接 `videosub-cf/README.md`，不在 sync.md 复制协议定义。
- `videosub-cf/README.md`：作为接口/字段/部署的唯一协议说明，补全错误信封中的 `code`、HTTP 429、`d1_daily_quota_exceeded`、读/写 `message`、固定字段 `status/message/code/data`、无 `Retry-After`、免费 D1 每日读/写额度与派生写入、UTC 00:00/北京时间 08:00 重置（额度数字注明 2026-12-26 核对并附官方 Pricing 链接）、读写通用与恢复/幂等语义、为什么本地 Miniflare 不能证明生产配额文案、vitest 如何注入模拟错误；更新引用错误响应/测试/部署说明处，不手改文档生成器产物。
- `videosub-cf/docs/architecture.md` 与 `videosub/docs/flows.md` 中描述 `onError`/推送失败/重试的段落同步为新行为，协议细节只链接 README 不复制；不改与配额无关的章节和契约。
- 拒收语义只沿用现有 `RejectRun.settle()`：`invalid_source` 的 line 及关联行、`invalid_translation` 的 tr 会在本轮 `finish` 清理，文档不得写成所有 `rejected` 行下一轮都会重推；未清理且仍待推的行才按原字段状态重新判定。
- 不改 `videosub/docs/config.md` / `.env.example` / migrations / 依赖；不把「每天 100,000」写成永久不变的承诺，而是标注核对日并链接官方页面。

## 实施步骤

分四批推进，每批结束停下汇报改动、验证结果与偏差，等确认再做下一批；每批只做本批文件范围内的修改，不执行 git add/commit/push。

1. **Worker 契约与分类器**：新建 `videosub-cf/src/utils/d1-quota.ts`、抽出错误处理器并接入 `videosub-cf/src/index.ts`；新增 `videosub-cf/src/utils/d1-quota.test.ts`（与源文件同目录的表驱动分类器单测）并在 `videosub-cf/test/server.test.ts` 补路由集成/精确信封断言及 Worker 级多批部分成功用例（本地 Hono 实例挂真实错误处理与 `push`，用 Proxy 包装 `env.DB`：第一批 tr 的 `db.batch` 调用原 `batch` 真实提交，第二批抛带官方写配额原文的 Error；300 条 tr 请求经 `onError` 返回 429，断言首批 250 条 tr/best/rev 已持久化、尾批 50 条及其 rev 未写入）。运行 `cd videosub-cf && npm test`、`npm run typecheck`、`npm run lint`，确认既有 500/批事务/回执测试不变；此批不含 Python 改动。
2. **Python 传输层**：改 `videosub/services/remote.py`（异常、一次性读体、识别）与 `videosub/tests/test_sync.py` 的 `RemoteHttpTests` 新用例。运行 `.venv/bin/python -m unittest videosub.tests.test_sync -v`；验证旧 5xx/4xx 摘要与重试用例保持通过。
3. **运行期停手与提示**：改 `videosub/services/memory.py`、`videosub/pipelines/sync_remote.py`、`videosub/pipelines/main.py`、`cli/sync.py`；先在 `videosub/tests/test_sync.py` 的 `FakeApi` 补 `QuotaExceededError = remote.QuotaExceededError`，再补启动/推送/并发修复/重置恢复/未知配额类型日志用例；新增**真实等待线程的锁内停手竞态用例**（放 `videosub/tests/test_sync.py`）：线程 A 走 `push_trs` 持有 `sync_lock` 并进入会因配额失败的 `_post`，用事件/包装锁确认线程 B 已通过锁外预检并阻塞在同一锁上，放行 A 使其抛 `QuotaExceededError`；断言异常在锁释放前已置好 `transport_ok=False`、`push_failed=True`、`quota_exceeded=True`（用包装 `sync_lock` 的探针或等价确定手段），B 取得锁后不调用 `_post`/`remote.push`、返回 0，全程底层调用仅有 A 的 1 次。再补 `_log_stop` 立即完整提示一次、`quota_notice_once` 幂等与 `_reset` 后新一轮可再次提示的用例；为 `quota_notice_once` 增加模块级 `threading.Lock` 保护判断/置位/log，`_reset` 同锁清标志，并用 Barrier 让多个线程同时调用断言完整提示只输出一次；在 `videosub/tests/test_sync.py` 补已写回行本地改分/改文本后 rev 清空、重跑再推并收敛的流程用例；在 `videosub/tests/test_sync_isolation.py` 补主流程两种收尾出口（正常结束与 `targets=()` 零目标早退）及 CLI 两种出口（含 `started=False`、配额专用汇总后缀、非配额失败保留旧后缀、退出码不变、完整提示总计一次）。另加外层收尾不重写状态回归：guard 已置位并退出锁、新一轮 `_reset` 清空标志后，旧线程进入入口外层 `except`/`_log_stop` 不得重新置位或打印旧配额提示（实现上外层不调用 `_mark_stopped`）；用 spy 断言正常锁内异常只调用 `_mark_stopped` 一次、外层 0 次。此批重点核对 `quota=None` 的 `_log_stop` 不出现 `None`、零目标早退不漏提示、既有 `FakeApi` 失败路径不因 `AttributeError` 回归。运行 `.venv/bin/python -m unittest videosub.tests.test_sync videosub.tests.test_sync_isolation videosub.tests.test_sync_lock -v`，并跑 `python -m compileall videosub cli`。
4. **文档与验收复核**：按单一协议源规则更新 `videosub-cf/README.md`（全部 HTTP/错误契约、额度与重置说明）以及 `videosub/docs/sync.md`（只写客户端流程并链接 README）、`videosub-cf/docs/architecture.md`、`videosub/docs/flows.md`；对照本计划逐项检查测试名称/断言与文档一致，并核对 sync.md 没有复制状态码、错误码、响应字段或响应头；运行两套完整测试（含 `test_sync_lock`）、typecheck/lint、`git diff --check`、`python .agents/skills/ticket/scripts/ticket.py check`（文档批不新增代码）。完成开发后在提交前按工单规则由用户指示再流转状态，不在本计划阶段改工单正文、目标版本或状态。

## 详细验收标准

Worker：

- [ ] `classifyD1Quota` 对官方写/读原文（顶层 `D1_ERROR:` 带或不带 `cause`、仅末端 `cause` 带原文）分别返回 `write`/`read`；大小写不同的官方句仍识别；忽略 `e.name`、`e.code`，不读取 `stack` 或请求参数等其它属性（只额外读取对象类型与自身 `cause` 引用）；`message` 为 undefined、对象等非字符串时安全跳过。
- [ ] 表驱动负例全部返回 `null`：`overloaded` 三句、`D1 DB storage operation exceeded timeout...`、`Network connection lost.`、`SQLITE_BUSY`/`database is locked`、UNIQUE/FOREIGN KEY 约束、账户存储上限、`Exceeded maximum DB size.`、通用 `D1_ERROR`/`7500`/`SQLITE_AUTH`、任意只含 `daily row write limit` 子串的非官方文案；`cause` 链成环/超过 4 层不挂死且不越界命中；外层 `DrizzleQueryError` 的 `Failed query/params` 含配额短语、`cause` 为 overloaded 时返回 `null`，`cause` 为官方配额时仍命中。
- [ ] 测试中可让 `prepare`/`batch` 抛出上述错误（或通过可测试的 handler 注入），经由 Worker `onError` 的 `/sync/push`、`/sync/stat`、`/sync/pull` 对读写配额都返回 HTTP 429，body 严格等于第 1 节写/读 JSON（键顺序、`status`、`message`、`code`、`data`；字节数分别为 156/155），无 `Retry-After` 等额外头/字段，不包含 D1 原始长文案。
- [ ] Worker 级部分成功用例：本地 Hono 实例挂真实错误处理与 `push`，Proxy `env.DB.batch` 对 tr 第一批调用原 `batch` 提交、第二批抛带官方写配额原文的 `Error`（含 `D1_ERROR:` 文案与 cause）；300 条 tr 请求返回 HTTP 429 与精确配额信封，body 无 `results`，首批 250 条 tr、对应 best、首批 tr/best rev 已持久化，尾批 50 条 tr 及其 rev 未写入。该用例锁定服务端「首批已提交、次批失败」，Python 流程测试锁定客户端未写回任何 rev 后的 `pull` 认领与续传，两者分工明确。
- [ ] 非配额错误仍返回 HTTP 500 `{"status":500,"message":"internal_error","data":null}`，现有 400/404/500、鉴权、批事务回滚、回执语义与全部既有 vitest 测试通过；配额日志只含 kind、method、path。
- [ ] `cd videosub-cf && npm test`、`npm run typecheck`、`npm run lint` 退出码均为 0；单文件分类器单元测试位于 `videosub-cf/src/utils/d1-quota.test.ts`（与源文件同目录），路由集成与 Worker 级多批用例保留在 `videosub-cf/test/server.test.ts`。

客户端传输与流程：

- [ ] 新异常是 `RemoteError` 子类；写/读 429 契约响应分别抛出 `QuotaExceededError` 且 `quota` 为 `write`/`read`，`str` 文案为第 3 节对应的中文句子；`quota=None` 时 `str` 为通用句子且不含 `None`。`_post` 恰好尝试 1 次，`time.sleep` 调用 0 次；响应体只被 `.read()` 一次（一次性 body 测试）；即使 `ZHSUB_SYNC_*` 调大分页也如此。
- [ ] 429 但缺 code、普通 429 JSON/HTML、坏 JSON、500 带配额 code、200 成功信封等不抛 `QuotaExceededError`：普通 429 只尝试 1 次并抛普通 `RemoteError`（包含既有 120 字符 body 摘要，不显示配额专用文案）；500 仍最多尝试 3 次（首次 + 2 次重试）且退避 0.5s→1.5s；既有多尝试/超时/截断/坏信封用例不变。
- [ ] 配额发生在 `startup` 的 `stat` 或 `pull`（读写两种），或 `push_lines`/`push_trs` 任一阶段：`transport_ok=False`、`push_failed=True`、`quota_exceeded=True`；本进程本轮后续 `push_*`、跨模型 `push_trs`、`repair_conflicts`、`finish`（含已在 `sync_lock` 上等待的线程）不再发任何远端请求；只在 `_reset`（新一次 `startup`）后清零 `quota_exceeded` 与 `quota_notice_shown`。运行中模拟跨过 UTC 零点，不会自动恢复发送。
- [ ] 失败处理与日志：`_mark_stopped` 只置状态不打印；`_log_stop` 对配额记录短日志，包含实际阶段 `{what}` 与 `str(exc)` 类型文案，不出现 `None`；`quota=None` 时同样停手且用通用句子；其它异常日志保持原格式。`FakeApi` 暴露的 `QuotaExceededError` 与 `remote.QuotaExceededError` 是同一类，既有失败路径用例无 `AttributeError` 且全部通过。
- [ ] `repair_conflicts` 在获取 `sync_lock` 前已有标志时直接返回；在等锁期间标志被置为真时，取得锁后也不调用 `_repair`/远端（并发测试覆盖）。
- [ ] 锁内停手与真实等待线程竞态回归：取得锁之后，`startup`、`_push_pending`（`push_lines`/`push_trs`）、`repair_conflicts`、`finish` 的停手状态首次置位都发生在 `_sync_guard` 的 `with sync_lock(mem)` 内、释放内层锁之前；`_mark_stopped` 仅由 `_sync_guard` 调用；各入口外层 `except` 不再调用 `_mark_stopped` 或按标志条件补偿置位，只保留 `_log_stop` 与返回失败值；获取锁本身或 guard 入口前的异常不置停手状态。用包装 `sync_lock` 的探针在异常离开 `_sync_guard` 正文而尚未执行原始锁的 `__exit__` 时断言 `transport_ok=False`、`push_failed=True`、`quota_exceeded=True`（或测试同等确定手段）。线程 A 走 `push_trs` 持锁并进入会抛 `QuotaExceededError` 的底层 `_post`；线程 B 已通过锁外预检并真实阻塞在同一 `sync_lock` 上；放行 A 后，B 取得锁不再调用 `_post`/`remote.push`、返回 0，全程底层调用仅 A 的 1 次；随后 `repair_conflicts`/`finish`/后续 push 均无远端请求。不得用「先手动置 flag 再调用」代替真实等待线程测试。
- [ ] 外层收尾不覆盖新一轮：`_sync_guard` 已在锁内把三个停手标志置位并释放锁后，模拟另一线程的新一轮 `startup`/`_reset` 把三个标志清回初始值，再让原线程进入入口外层 `except`/`_log_stop`；断言语义上不会把 `transport_ok`/`push_failed`/`quota_exceeded` 写回旧值、不会因新一轮 `quota_notice_shown=False` 再次输出旧配额提示（实现上外层不调用 `_mark_stopped`；用 spy/调用计数断言正常锁内异常路径 `_mark_stopped` 恰好一次、外层 `except` 0 次）。获取锁或进入 guard 前的内部异常只记日志并返回失败、不置停手状态。
- [ ] 首个配额失败后，所有待推行仍在本机 `pending_*`/待推集合中，`rev` 未被伪写回，没有把行标 rejected；主流程正常有目标时本地翻译与其它视频仍继续（CLI 与零目标早退不启动翻译），主流程退出码仍只按视频成功数（成功 0、有失败 2），CLI 同步失败仍为 1。
- [ ] 主流程收尾与提示去重：正常有目标运行结束后，首次配额失败时已立即出现完整 `quota_notice()` 一次（当时本轮翻译/后续视频尚未收尾），`完成: 成功…` 汇总之后不再出现完整提示；`targets=()` 且 `startup` 的 `stat` 遇配额时，提示在失败时立即出现，随后仍输出「没有需要处理的视频…」，完整提示总计一次，子进程/翻译未被调用、退出 0。另用人工置 `quota_exceeded=True`、`quota_notice_shown=False` 的兜底用例确认两个收尾出口各会补输出一次（只作兜底，不替代立即提示断言）。
- [ ] CLI 两种出口与提示去重：`startup` 遇配额使 `started=False` 时，完整提示在 `startup` 内已立即出现一次并返回 1，CLI 既有启动失败短日志后不重复；推送/收尾阶段遇配额时，提示在失败时已立即出现一次，汇总行使用 `（D1 配额用尽，见上方提示）` 而非 `（部分失败，本地待推编号保留为空）`，之后不重复，返回 1；非配额失败的汇总后缀与退出码保持原样；成功的 CLI 仍返回 0 且无配额提示。同样用兜底状态断言两个出口的幂等补漏调用。
- [ ] `quota_notice()` 完整文案包含「D1 每日免费配额已用尽」「本轮同步已停止」「已有本地翻译不受影响」「未同步的数据保留在本机」「已成功写回、且本轮未再被本地改动的行不重传」「之后本地新版本会按既有规则再次同步」「UTC 00:00」「北京时间 08:00」「运行 python cli/sync.py 续传」「默认同步本机已安装的翻译引擎」「--fast」「--engines」「--model」「--all-models」「--db」「ZHSUB_HOME」「若原次通过 --db 指定数据库」「在相同的 ZHSUB_HOME 下运行」「仅重跑主程序在视频全部已完成或被跳过」「--skip-done」「不会补推待推译文」「不会自动等待或重试」；不得出现「主程序可重新运行」或把重跑主程序当作等价续传的指引，不得把 `--db` 说成主程序参数，也不得出现「所有已写回行永远不重传」的绝对说法。首次配额失败时 `_log_stop` 立即输出完整提示一次并置 `quota_notice_shown`；`quota_notice_once` 仅在 `quota_exceeded` 为真且 `quota_notice_shown` 为假时输出，重复调用无输出；`_reset` 后下一轮再次耗尽可重新输出一次。所有配额提示出口调用同一函数。提示不声称当前正在翻译：CLI 两种出口与主流程零目标早退的完整输出不得出现「本地翻译继续」；主流程正常路径仍独立断言翻译与子进程继续。核对现行文档、测试与代码文案（不含历史计划文件）不含「已收到回执的不会重传」及同类失实表述。
- [ ] 提示锁并发回归：用 `threading.Barrier` 让多个线程同时调用 `quota_notice_once(mem)`（`mem.quota_exceeded=True`、`quota_notice_shown=False`），断言 `quota_notice()` 完整文案只输出一次、最终 `quota_notice_shown=True`；无配额或 `mem is None` 时无输出；`_reset` 在同一锁下清零后可再次输出一次。锁只包判断、置位和 `log`，不获取 `sync_lock`，不发生锁顺序反转。
- [ ] Python 流程测试（FakeApi 模拟服务端状态；Worker 端真实多批失败由上面的 Worker 级用例单独锁定，本用例不启动真实 Worker）：配额前的成功页已写回 rev 且在本轮未再改动时不再进入待推；配额后的页全部保留待推，重跑（重新 `startup`+push，模拟额度已重置）后续传成功且不重复写已有行。部分成功场景模拟服务端已提交第一批 `tr`/`best`/rev R1、本次请求却返回配额 429（无 results），断言客户端未写回任何 rev；重置后重新运行，断言 `startup` 先拉回 R1 与 best、本地该批 rev 变为 R1 并退出待推，实际只推送第二批剩余行；再直接重发已提交行返回 `unchanged` 的协议级断言保留并通过。另补本地再改动场景：对已写回 R1 且分数非空的行，在本地提高分数（或修改文本并让 updated_at 更晚），现有保存/补分逻辑把 rev 清空；重跑 `startup` 时 `apply_pull` 不覆盖本地更优或更新的版本（`memory.py:620-625`），该行重新进入待推并发送，按既有规则收敛（`unchanged`／新 rev／`conflict`），本地新版本仍保留并参与同步；写回后未改动的行仍正常认领 R1。
- [ ] `.venv/bin/python -m unittest videosub.tests.test_sync videosub.tests.test_sync_isolation videosub.tests.test_sync_lock -v` 全部通过；`python -m compileall videosub cli` 通过；`git diff --check` 干净。

文档：`videosub-cf/README.md` 是唯一协议/字段/部署说明，完整写明 HTTP 429、`code=d1_daily_quota_exceeded`、读/写 `message`、固定 `status/message/code/data` 信封、无 `Retry-After`、免费 D1 每日 100,000 写/5,000,000 读与派生写入、UTC 00:00（北京时间 08:00）重置（注明 2026-12-26 核对并附官方 Pricing 链接）、读写通用及幂等恢复与测试注入说明；`videosub/docs/sync.md` 只写客户端流程：如何识别、一次停手、本轮范围、提示与去重、重置后手动续传（只指引 `python cli/sync.py`；默认同步本机已安装的翻译引擎，原次用 `--fast`/`--engines` 等非默认模型范围时用 `--model` 列出对应模型或按默认范围，原次通过 `--db` 指定数据库时带相同参数、通过 `ZHSUB_HOME` 切换库时在相同环境变量下运行；说明全部已完成或被 `--skip-done` 跳过时重跑主程序不会补推已有待推 tr）、已写回后本轮未再改动不重传与之后本地新版本再次同步、部分成功后重跑幂等，并链接 README，不复制状态码/错误码/响应字段/响应头/额度与重置说明；提及拒收只按 `RejectRun.settle()` 的现有清理范围表述，不声称所有 `rejected` 行下一轮都会重推；`videosub-cf/docs/architecture.md`、`videosub/docs/flows.md` 只更新职责描述并链接协议源；说明零目标重跑与 CLI 的提示出口，并注明 `--db` 仅属于同步 CLI、主程序通过 `ZHSUB_HOME` 等环境切换库；未改无关文档或生成物。

## 风险与恢复方式

- 误把非配额当配额会让本轮莫名停手。缓解：只匹配官方完整句首、`D1_ERROR:`/末端 cause 候选、跳过带 cause 的 DrizzleQueryError 外层，并用 overload、params 陷阱等负例锁定；命中不了新文案时退化为现有通用错误，不会误停，只会少一次友好提示。若 Cloudflare 改文案，可仅补分类器与测试后重新部署 Worker，客户端不依赖文案判定。
- 误把配额当普通错误会让本轮白重试。缓解：契约 code 由 Worker 固定下发、Python 同时校验 HTTP 429 与 envelope；测试覆盖读/写两种配额及 stat/pull/push 全路径；上线后若发现新形态，保留现有通用重试与退出码，不阻塞翻译；Hotfix 可回滚 Worker 或客户端任一侧。
- 提示出口遗漏或重复会导致用户不知道原因。缓解：首次配额失败在 `_log_stop` 立即完整输出一次，收尾出口仅通过 `quota_notice_once` 幂等兜底；验收分别锁定主程序正常收尾、主程序 `targets=()` 零目标早退、CLI `started=False`、CLI 部分失败与成功无配额五条路径，既验证立即出现和总计一次，也验证收尾不重复与兜底补漏。若零目标路径漏测，优先补测而非改控制流。
- 共享提示若写「本地翻译继续」会在仅同步的 CLI、零目标早退等场景误导用户；统一使用中性表述「已有本地翻译不受影响」，并在无翻译入口的验收中显式禁止出现「本地翻译继续」；主流程正常路径保留翻译与子进程继续的行为断言。
- 续传指引若让用户重跑主程序，会造成「看起来完成但待推 tr 未补推」：提示与文档只让用户用 `python cli/sync.py`；默认同步本机已安装的翻译引擎，原次使用 `--fast`/`--engines` 等非默认模型范围时用 `--model` 列出对应模型或直接用默认范围；原次通过 `--db` 指定数据库时带相同参数，原次通过 `ZHSUB_HOME` 切换数据库时在相同环境变量下运行；并说明视频全部已完成或被 `--skip-done` 跳过时重跑主程序不会补推已有待推 tr；`--db` 只属于同步 CLI、不是主程序参数；验收同时检查文案不含「主程序可重新运行」及等价说法。若将来希望主程序也能续传，须另开改动，不在本计划里暗改流程。
- 测试替身与实现脱节：`FakeApi` 整块替换 `sync_remote.remote`，新增异常类必须同步暴露；`quota=None` 必须走真实 `str(exc)` 日志并测试无 `None`，不能只测有类型的读写异常。
- 部分成功后的重跑依赖现有 `startup` 拉取认领与协议幂等，这是本方案的关键假设；用新增的 Worker 级多批失败用例与 Python 端到端模拟用例共同锁定。若测试暴露当前 `has_rev`/`apply_pull` 或 `unchanged` 回执不能认领已提交批，则暂停并回到计划修正，不在实现中偷加清 pending 或改成按行状态写入。
- 本地再改动与「不重传」措辞：写回后本地保存新译文/补分等会按现有规则清空 rev；满足 `apply_pull` 保护条件（本地分数更高，或同分 updated_at 更晚）的本地版本不会被 R1 覆盖，并会作为新版本再次进入待推。配额停手不改这些规则；提示、文档与验收只承诺「已成功写回、且本轮未再被本地改动的行不重传」，并用已写回行本地改分/改文本的流程用例锁定，不能为维持简化文案而禁止本地改动或丢弃新版本。
- 多进程并发（如主程序与 CLI）各自最多发送一次并各得到一个 429；持久化全局冷却会引入跨进程/时钟问题，本方案不做，文档与文案只承诺「本进程本轮」。同一进程内由 `_sync_guard` 在释放内层锁前完成停手状态置位、等待线程取得锁后先复查挡住；并发回归必须真实让线程等待锁，不允许退化为未持有内层锁时在正常临界段置位或仅测试「先手动置 flag」。
- 兼容与回滚：新 Worker + 旧客户端仍会 4xx 即停并看到英文摘要；旧 Worker + 新客户端退回 500 三次与通用提示；数据协议不变，未引入迁移/环境变量/依赖。客户端用新协议时先部署 Worker 再部署客户端；回滚顺序任意，不丢数据。
- 配额计数、Analytics 延迟和 GraphQL 口径不适合做正确性前提，本方案明确不做；真实耗尽生产配额验证不在验收范围，避免制造停服；已用官方原文、workerd 源码与表驱动/集成注入测试闭环。

## 待确认事项

无阻塞的技术或产品待确认项；上述错误契约、状态码、停手范围、提示文案与出口覆盖、默认分页与退出码均已定。两项流程决定不在本计划内自行改变：是否把 VZS-5 的目标版本设为 `v0.2.0`，以及何时把它从 `ToDo` 流转到 `Ready to Dev`；均等用户明确指令。本计划确认后仍不自动开始开发。
