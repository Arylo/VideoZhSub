# v0.1.0 开发计划

> 归档说明：v0.1.0 已 Released。本文件是工单制度启用前的开发计划原文，制定时标注为草案；保留原文作为历史记录，不再更新、不据此拆分或补录工单。版本状态见 [v0.1.0 里程碑](../MILESTONE.md)。

> 制定日期：2026-12-16
> 基线：`develop` @ `18faa5d` + 当前已暂存改动（104 个文件，+11186 / -171，尚未提交）
> 状态：草案，待确认。确认本计划不等于批准执行；后续按批次推进，每批结束停下汇报。

## 1. 版本目标

v0.1.0 在现有本地字幕流水线（识别 → 清洗 → 翻译择优 → 字幕）之上，交付**可选的多机翻译记忆同步**：

- 多台机器通过一个轻量的 Cloudflare Worker 共享翻译记忆；视频解析、模型推理、打分和写字幕仍全部在本地。
- 不配置 `ZHSUB_SYNC_URL` / `ZHSUB_SYNC_TOKEN` 时保持纯本地工具；同步启动失败或中途失败都不能阻塞翻译和出字幕。
- 交付的不只是接口代码，还包括可重复的升级路径、部署步骤、验证和限制说明。

### 发布判定（全部满足才能发布）

1. 无同步配置和 `--no-memory` 路径与原来一致：不发起任何同步请求，不改变字幕产物与退出码。
2. 旧本地库可以通过 `0004_sync.sql` 升级；升级前的备份、失败恢复和备份表处置有明确说明。
3. 真实 Python 客户端能对真实 Worker + D1/KV（预发环境）完成 `stat → pull → push`、冲突修复和 best 收敛。
4. 关键失败路径已覆盖：启动同步失败、分页中途失败、推送失败、同分冲突、全命中缓存、1000 行批次边界。
5. Windows 的同步并发安全得到解决，或在启用同步时被明确阻止并文档化；不能默认带着仅进程内加锁的实现发布。
6. 文档与实际代码一致，云端 `npm run lint`、`npm test` 和本地测试全绿，无凭据进入仓库。

## 2. 当前基线

当前已暂存改动已经包含 v0.1.0 的主体能力，后续计划以它为基础，不重新设计。

| 区域 | 已落地的内容 | 主要位置 |
| --- | --- | --- |
| 文档与仓库边界 | `docs/` 收敛为全局总览；本地与云端文档各自归属；测试移入 `videosub/tests/`；补总架构、总流程图、同步与数据库说明 | `docs/`、`videosub/docs/`、`videosub-cf/docs/`、`AGENTS.md` |
| 模型身份与迁移 | 适配器 `id` 改为 26 位 ULID；本地 `model` 改为主键 `id`、`name` 唯一；`tr` 主键改为 `(line_id, model_id)`；旧库迁移会映射历史模型，`tr` 按分数/更新时间合并同键译文，`tr_sec` 按更新时间/rowid 合并映射后同键的行；保留 `_old_model_0004` / `_old_tr_0004` / `_old_tr_sec_0004` 备份表 | `videosub/migrations/0004_sync.sql`、`videosub/modelhub/catalog.py`、`videosub/services/memory.py`、`videosub/services/models_db.py` |
| 本地同步 | `rev` 列与 `rev` 账本；可选同步配置；`stat/pull/push` 传输、120 秒超时、最多 3 次尝试；启动拉取；每个顶层视频（含单个视频）固定一个子进程，子进程继承最终 engines / polish 且只写本地；子进程退出后父进程统一按 line → 各最终模型 tr → 冲突修复推送；本地 best 可写，新远端修订覆盖本地；收尾按条件拉 best | `videosub/services/remote.py`、`videosub/services/memory.py`、`videosub/pipelines/sync_remote.py`、`videosub/pipelines/main.py`、`videosub/pipelines/translate.py` |
| 手动同步 | `cli/sync.py` 与 `cli/sync.args.py`：`--model`（名称或 id）、`--all-models`、`--db`；未配置返回 2，启动失败或部分推送失败返回 1，成功返回 0 | `cli/sync.py`、`cli/sync.args.py` |
| 云端服务 | Hono Worker，`GET /health` 免鉴权，`/sync/stat`、`/sync/pull`、`/sync/push` 走 Bearer；D1 五张表（line / tr / best / model / rev）；KV 只存 token；条件写入、逐条回执、best 重算与编号在同一事务；含 23 个模型种子 | `videosub-cf/src/`、`videosub-cf/migrations/` |
| 配置与测试 | 新增 `ZHSUB_SYNC_URL` / `ZHSUB_SYNC_TOKEN`，`.env.example` 与 SPEC 一致；Python 覆盖账本、拉取应用、写回守卫、重试、启动顺序、子进程继承与父进程统一推送、本地 best 与远端覆盖、缓存命中；云端覆盖鉴权、校验、分页、冲突、best、回滚和最大批次 | `videosub/utils/env.py`、`videosub/tests/test_sync.py`、`videosub-cf/test/server.test.ts` |

### 编写本计划时的只读验证

| 检查 | 结果 |
| --- | --- |
| `.venv/bin/python -m unittest discover -s videosub/tests -v` | 76 个测试通过（1.091s） |
| `cd videosub-cf && npm test` | 20 个测试通过（1 file） |
| `cd videosub-cf && npm run lint` | formatter、oxlint（0 errors / 0 warnings）、tsc 均通过 |
| `.venv/bin/python cli/gen_env_example.py --check` | `.env.example` 与 SPEC 一致 |

以上只说明单元/组件层当前为绿；尚未对真实 Cloudflare 环境做部署和联调，也未用真实旧库做升级演练。

## 3. 发布前缺口

| 编号 | 缺口 | 依据与影响 |
| --- | --- | --- |
| G1 | Windows 跨进程锁尚待真机验证 | 已改用 `filelock.FileLock` 提供跨平台文件锁，同线程可重入并保留线程互斥；目前只在 macOS 验证了双线程、双进程和异常释放。发布前需在 Windows 实机或 CI 上重跑锁测试，确认支持边界。 |
| G2 | 没有跨语言、真实 HTTP 的端到端验证 | 本地 `test_sync.py` 使用 `FakeApi`，云端 `server.test.ts` 使用 Miniflare 的 `SELF.fetch`；两边各自为绿不等于 Python `remote.py` 与 Hono 的字段、信封、游标、错误码完全对齐。 |
| G3 | 主流程接入与手动 CLI 的测试部分补齐 | `test_sync_isolation.py` 已覆盖每个视频独立子进程时父子进程的同步职责划分、推送顺序、本地 best 与远端覆盖，`test_sync_lock.py` 覆盖同步锁；仍缺 `cli/sync.py` 的参数/退出码组合，以及带同步标志的真实子进程链路。 |
| G4 | 真实旧库升级与恢复流程未演练 | 升级前备份、0004 核对、失败回滚与 `_old_*` 保留/清理已写入 `videosub/docs/upgrade.md`；尚未用真实旧库样本实际走一遍迁移和恢复。 |
| G5 | 文档漂移需在发布前复阅 | 已补 `videosub/docs/upgrade.md`、`videosub/modelhub/AGENTS.md`，修正 `payload.json` 残留、`memory.md` 旧残段和 `docs/dev.md` 手抄结构；发布前仍需再核对链接和实际行为。 |
| G6 | 发布动作尚未发生 | 当前只有 `videosub-cf/package.json` 的版本号是 `0.1.0`；没有 git tag、发布说明、预发部署记录或最终回归结论。 |

## 4. 范围边界

### 本版包含

- 本地模型身份迁移与 0004 同步迁移的升级、备份和回滚说明。
- 本地同步的拉取、推送、冲突修复、best 收尾、失败降级、父子进程协作与手动 CLI。
- `videosub-cf` 的接口、D1/KV 部署、迁移、鉴权与 token 轮换。
- 发布前的端到端验证、并发安全、测试补齐、文档收口与发布判定。

### 本版不包含（留待后续）

- 管理页面、可视化统计、账号/多租户、token 管理 UI。
- 后台定时同步、常驻同步进程、同步进度查询或 `--dry-run`。
- 历史版本快照/回滚 UI、删除同步（墓碑）、远端删除本地数据。
- 视频、原文字幕、模型权重的同步；云端仍只存翻译记忆和模型目录。
- 对 `_old_*` 备份表的自动清理迁移；v0.1.0 保留它们用于回滚，后续版本再单独处理。
- 本地翻译模型、流水线质量或速度的改造；除非联调中发现阻断 v0.1.0 的问题。

## 5. 工作项

标记为 P0 的工作项是发布阻断项；P1 在资源允许时本版完成；P2 明确不在本版执行。人日为单人粗估，仅供排期参考。

### P0-1 Windows 跨进程同步锁（约 1 人日）

- 问题：`sync_lock` 在 Windows 只有进程内可重入集合，没有操作系统级互斥（G1）。
- 交付：为 Windows 补跨进程互斥（文件锁或等价的单写者机制），保留同线程可重入、异常时释放、不永久留下不可用锁的行为；POSIX 的 `flock` 行为不变。
- 涉及：`videosub/pipelines/sync_remote.py`、`videosub/tests/test_sync.py`（或新增同步锁测试文件）、`videosub/docs/sync.md`。
- 验收：两个进程同时 `startup` / `push` 同一个库时不会交错推进 `localRev`；持锁方抛异常后另一进程可继续；Windows 不再只靠线程锁。若本版决定不支持 Windows 同步，则必须在启用时明确拒绝并写进文档，不能静默降级。
- 依赖：无。**默认按“补齐 Windows 锁”执行。**

### P0-2 真实客户端 ↔ Worker 的端到端契约测试（约 1 人日）

- 问题：两侧测试各自使用替身，跨语言协议可能漂移（G2）。
- 交付：用真实 Hono Worker（本地 workerd/Miniflare 或 `wrangler dev`）加真实临时 SQLite，通过 `ZHSUB_SYNC_URL` / `ZHSUB_SYNC_TOKEN` 驱动 Python 客户端，覆盖 `stat → pull → push`；至少验证：多页整条 rev、逐条回执写回、冲突后补拉、best 收敛、未知 rev/认证失败的 4xx、服务端 5xx 的 3 次尝试上限。
- 涉及：`videosub/tests/`、`videosub-cf/test/` 或仓库根的联调脚本；不改变线上协议，除非发现缺陷。
- 验收：测试不依赖手写假响应即可发现字段名、信封、游标和错误码不一致；命令、所需依赖写进测试说明或 `videosub/docs/sync.md`。
- 依赖：P0-4 可并行。

### P0-3 主流程与手动 CLI 集成测试（约 0.5 人日）

- 问题：核心接入点和退出码尚未被测试锁住（G3）。
- 交付：覆盖父进程是唯一同步者：所有顶层视频（含只有一个时）各自在子进程中运行，子进程继承最终 engines / polish、只读写本地库且不接远端传输；子进程退出后（无论退出码）父进程按 `line → 各最终模型 tr → 冲突修复` 推送，失败就停止后续推送且不影响视频退出码。另覆盖本地 best 可按分数规则写入、新远端修订覆盖本地、无新修订或同步失败保留本地；子进程退出后的推送顺序、全命中缓存仍补推积压、启动失败与中途推送失败的“翻译继续、本轮停止推送、下一轮重试”、取锁失败降级、收尾仅在确有 tr 写入且未失败时看 best；`cli/sync.py` 的 `--model`（名称和 id）、`--all-models`、`--db`、未知模型、未配置、启动失败、部分失败的退出码。
- 涉及：`videosub/tests/test_sync.py`、`videosub/tests/test_sync_isolation.py`（必要时再拆出新文件）、`cli/sync.py` 的测试入口。
- 验收：至少一个集成测试走 `main.run()` 并由真实（临时）记忆库、模拟远端确认上述顺序与降级；CLI 退出码 0 / 1 / 2 均有用例。
- 依赖：无。

### P0-4 旧库升级与恢复演练（约 0.5 人日）

- 问题：复杂迁移缺少真实升级样本和恢复说明（G4）。
- 交付：构造 0003 形态样本库（含同 `line_id` 多 engine 的重复译文、旧 id、目录外模型、缺失 `model_id`、`tr_sec` 别名碰撞、`best`），执行 0004 后核对：模型映射为目录 ULID、`tr` 主键与去重符合规则、`tr_sec` 按映射后身份去重（更新时间新、同一时间 rowid 小）并补齐 `created_at`、`best` 引用同步改写、三张旧表仍在、分数与未合并内容无意外丢失。补“升级前备份文件 → 失败恢复 → 备份表保留与后续清理”的文档；不要在 0004 里自动删备份表。
- 涉及：`videosub/migrations/0004_sync.sql`（发现缺陷才改）、`videosub/tests/test_db.py`、`videosub/docs/database.md`、`videosub/docs/sync.md`。
- 验收：按文档可复现升级与恢复；失败时能用升级前的数据库文件完整回退；备份表不会被误当业务表参与同步。
- 依赖：无。

### P0-5 预发环境部署与回滚演练（约 1 人日）

- 问题：目前只有部署文档，没有实际部署证据（G6）。
- 交付：使用非生产的 Cloudflare 资源按 `videosub-cf/README.md` 从干净状态走通：`npm ci`、创建 D1/KV、填占位配置、`d1 migrations apply --remote`、写入 token、`npm run deploy`、`GET /health`、鉴权请求、23 个模型种子的 `model` 流拉取；再用真实 Python 客户端完成一轮拉取/推送/冲突/best 冒烟。验证 KV 中逗号/换行分隔的多 token 轮换；记录回滚步骤（回退 Worker 版本；本地库恢复升级前备份）。所有真实 id/token 只留在本机配置，不写入仓库或计划。
- 涉及：`videosub-cf/README.md`、`videosub/docs/sync.md`（只补实践中缺失的步骤）；部署本身需要用户授权并提供/确认 Cloudflare 资源。
- 验收：干净环境可重复完成部署；测试 token 轮换后旧、新 token 都可用；轮换/撤销后行为符合文档；回滚路径有人验证并记录结果（不记录密钥）。
- 依赖：P0-2；执行前需用户明确授权操作真实云资源。

### P0-6 文档收口与发布（约 0.5 人日）

- 问题：失效引用、模块清单缺口与发布元数据缺失（G5、G6）。
- 交付：修正 `videosub/docs/sync.md` 的测试引用；在 `docs/dev.md` 收录 `remote.py`、`sync_remote.py`、`cli/sync.*` 与同步迁移；核对 README、local/cloud 文档、`AGENTS.md` 不再描述旧协议（`/check`、时间窗口等）；明确 v0.1.0 的支持边界和已知限制；准备发布说明与版本标记方案。
- 涉及：`README.md`、`docs/dev.md`、`videosub/docs/sync.md`、`videosub/docs/database.md`、`videosub/docs/flows.md`、`videosub-cf/README.md`、本计划的状态记录。
- 验收：文档无失效本地链接或缺失文件引用；按新用户视角可从 README 走到安装、部署、同步与排错；发布说明列出范围、迁移注意事项和已知限制。
- 依赖：P0-1 至 P0-5 的结论。

### P1-1 诊断与安全检查（约 0.5 人日）

- 交付：确认同步汇总能说明各流拉了/推了多少、失败在哪一阶段；日志不含 token、Authorization 请求头或完整密钥；复核云端错误正文不回显敏感信息；检查仓库与 README 示例无真实凭据。
- 验收：人为让 401/400/5xx 失败时，用户能从日志和 CLI 退出码定位到阶段；用搜索/人工检查确认仓库内没有真实 token。
- 依赖：P0-2。

### P1-2 大数据量首推冒烟（约 0.5 人日）

- 交付：用合成数据跑一次超过单批 1000 行的 `line` / `tr` 首次推送和拉取，记录耗时、内存与是否正确分页/分批；确认没有一次性加载全量待推数据。
- 验收：计数正确、无重复 rev、无漏行；结果写进发布说明或测试记录（不设脱离硬件的虚构性能门槛）。
- 依赖：P0-2。

### P2（本版不做，记录备查）

- 同步状态/诊断子命令、`--dry-run`、后台或定时同步。
- 历史版本、回滚/撤销 UI、删除同步、墓碑。
- 多租户、管理页面、token 管理 UI、限流与配额。
- `_old_*` 备份表的自动清理迁移。

## 6. 发布前验收场景

| 场景 | 预期 | 主要归属 |
| --- | --- | --- |
| 未配置 URL/token，或 `--no-memory` | 不发同步请求，字幕/退出码与纯本地路径一致 | P0-3、P0-6 |
| 启动同步失败（401、网络、坏响应） | 照常识别、清洗、翻译、写字幕；本轮不推送；本地 best 仍按分数规则可写；下次启动重试 | P0-2、P0-3 |
| 拉取任一分页失败 | 整条 rev 不应用、不写账本、不推进 `localRev`；翻译继续 | P0-2 |
| 推送失败或重试用尽 | 本轮后续推送停止；未确认行 `rev` 仍为空；翻译继续；下次补推 | P0-2、P0-3 |
| 同 `(line_id, model_id)` 多端有不同译文 | 分数高者胜；同分 `updated_at` 新者胜；完全相同同分同时间保留服务端；冲突补拉不改写账本游标 | P0-2 |
| 一轮同步成功且有 tr 写入 | 拉取最新 best，新的远端修订覆盖本地；没有 tr 写入不额外查 best | P0-2、P0-3 |
| 全部命中缓存但存在待推积压 | 仍先推 line，再推各最终模型的 tr | P0-3 |
| 单批 1000 行边界与多页拉取 | `line` / `tr` 正确分批，逐条回执写回而不是套用顶层 rev | P0-2、P1-2 |
| 旧库升级 | 模型 id、引用、主键、去重符合迁移规则；备份表保留；可回退 | P0-4 |
| Windows 两进程同库同步 | 同步写入串行，账本不交错；异常后可恢复 | P0-1 |
| token 轮换 | 逗号/换行分隔的多 token 生效；不泄露到仓库或日志 | P0-5、P1-1 |

## 7. 执行顺序与批次

按批次执行，每批结束停下汇报，等用户明确说继续后再进入下一批：

1. **批次 A — 代码与测试补强（P0-1 ~ P0-4）**：先处理 Windows 锁与数据升级安全，再补真实端到端和主流程/CLI 集成测试；结束汇报测试结果与改动范围。
2. **批次 B — 预发与发布前验证（P0-5、P1-1、P1-2）**：需要用户授权使用的 Cloudflare 预发资源；完成部署、端到端、回滚、密钥检查和数据量冒烟；结束汇报部署验证结论（不贴密钥）。
3. **批次 C — 文档与发布（P0-6）**：更新文档、发布说明与版本标记；完成全量回归，汇总发布判定。

若批次 B 的真实云资源暂时不可用，不得用本地假响应冒充部署验证；可先完成批次 A 与不依赖云资源的文档项，并把发布状态保持为未就绪。

## 8. 验证与发布清单

- [ ] `compileall` 与全量 `python -m unittest discover -s videosub/tests -v` 通过。
- [ ] `cd videosub-cf && npm run lint && npm test` 通过。
- [ ] 端到端测试和主流程/CLI 集成测试纳入常规测试命令并通过。
- [ ] 旧库升级、备份恢复演练通过并有记录。
- [ ] 预发环境部署、token 轮换与回滚演练通过。
- [ ] 无配置、同步失败、冲突、分页失败等验收场景逐项通过。
- [ ] 文档引用/模块清单/已知限制核对完成。
- [ ] 版本号、发布说明与 tag 方案确认；当前只有 `videosub-cf/package.json` 版本为 `0.1.0`。
- [ ] 提交范围与完整 commit message 经用户二次确认后才提交；不主动 `git add`，tag/push 等另行征得同意。

## 9. 已完成 / 未完成边界摘要

- **已具备**：0004 迁移与模型 ULID 身份改造、本地同步账本/拉取/写回/冲突/best、主流程与手动 CLI 接入、云端接口与数据库迁移、云端与本地组件测试、架构/流程/数据库文档主体。
- **尚未完成**：Windows 跨进程锁、真实客户端↔Worker 端到端、主流程/CLI 集成测试、旧库升级恢复演练、预发部署与回滚、文档收口与发布动作。
- 本计划只定义上述剩余工作；在收到明确的执行指令前不修改代码、不提交、不部署。
