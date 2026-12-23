# PLAN-2 运维文档化 SQL 清理探针数据

- 制定时间：2026-12-23T01:04:44+08:00
- Git 基线：intergration/v0.2.0@077836（tree 380016）
- 工作区：未提交修改 3 项（HEAD tree 不包含）
- 替代计划：[PLAN-1](PLAN-1.md)

## 目标与依据

- 按用户反馈改走运维手工 SQL：这是之前联调探针留下的调试数据，不再为它新增删除接口，也不改 Worker 代码、路由或客户端。
- 清理对象是 `tr` 行 `line_id='__probe__'`、`model_id='01M9YH80XZJJWBWZEKS8DS562B'`、`rev='01MA4D5SGE6ED43X139F9PC56Z'`，同批写入的该行 `best` 行，以及对应的两条 `rev`（`tr` 侧已知 rev，和 `source='best'` 且 `created_at` 在 1797591852550～1797591852700 之间的 `best` 侧 rev）。
- 之所以可以直接删 `rev`，是因为这批数据是调试遗留，从未被真实客户端同步消费；同时必须用预检和 SQL 守卫确认没有任何其他数据行引用待删 rev。若预检发现 rev 被其他行共享或无法确认未被客户端消费，就停下，不执行删除 rev 的清理文件。
- 交付一条可复制的 SQL 运维路径：只读预检查询 + 单文件事务执行的清理 SQL + 执行后核对查询。本文件替代 [PLAN-1](PLAN-1.md)，PLAN-1 的删除接口方案不实施。

## 详细方案

### 为什么用 `wrangler d1 execute --file` 而不是手工拼 `--command`

- 本仓库使用的 wrangler 4.171.1 中，`d1 execute --file` 在远端走 D1 import；wrangler 会提示执行失败时数据库回到执行前状态，D1 会把文件里的语句放在一个事务中执行。多条清理语句放在同一个 SQL 文件里，能避免删了一半的中间状态。
- 多条语句的 `--command` 在 wrangler 远端路径上直接作为 SQL 文本提交，不能据此保证整批原子；文档明确要求把清理内容保存为临时文件后用 `--file` 一次执行，不拆成多条 `--command`。
- SQL 文件不放入 `migrations/`（会被当作结构迁移），只作为运维文档附件存放；不新增数据库迁移。

### 改动文件

1. 新增 `videosub-cf/docs/cleanup-probe.sql`：一次性清理脚本，只包含三条按顺序执行的 DELETE，不写 `BEGIN`/`COMMIT`（由 wrangler/D1 事务包裹）。
   - 删除 `best`：`line_id='__probe__'`，且 `rev` 属于 `source='best'`、`created_at BETWEEN 1797591852550 AND 1797591852700` 的 rev。
   - 删除 `tr`：`line_id='__probe__'`、`model_id='01M9YH80XZJJWBWZEKS8DS562B'`、`rev='01MA4D5SGE6ED43X139F9PC56Z'` 三者同时精确匹配。
   - 删除 `rev`：目标为已知 `tr` rev，或 `source='best'` 且在时间窗口内的 rev；同时加 `NOT EXISTS` 守卫，要求 `tr`、`best`、`line`、`model` 都不再有行引用该 rev。这样即使有其他行共享同批 rev，也只会留下 rev 行，不会造成悬空引用。
   - 附带短注释说明脚本仅用于这批探针数据，不适用于其他行。
2. 新增 `videosub-cf/docs/maintenance.md`：运维清理说明，按顺序给出：
   - 适用范围、风险和前置确认：确认是联调探针遗留、确认目标 rev 未被真实客户端同步消费；执行前先导出备份；执行时避免同时有同步写入。
   - 只读预检查询与期望结果：分别核对目标 `tr` 恰好 1 行、目标 `best` 恰好 1 行且 rev 指向时间窗口内的 `best` rev、两条目标 rev 存在且 source/时间符合预期、除待删目标行外没有其他 `tr`/`best`/`line`/`model` 行引用目标 rev、`line_id='__probe__'` 在 `tr` 中没有其他模型行（避免删掉 `best` 后剩余行缺 best）。同时记录 `line` 表 `id='__probe__'` 是否存在；本脚本不删除 `line` 行，若存在且引用了目标 rev 则停止。
   - 备份命令示例：`npx wrangler d1 export videosub --remote -c wrangler.deploy.toml --output {备份文件路径}`（实际使用时替换为本地备份路径，不提交备份文件）。
   - 执行命令（在 `videosub-cf/` 下，使用本地生成的部署配置）：`npx wrangler d1 execute videosub --remote -c wrangler.deploy.toml --file docs/cleanup-probe.sql`。说明需要已登录 Cloudflare 且存在 `wrangler.deploy.toml`（未生成时先在仓库根运行 `npm run build -w devops`），不要把真实配置或 token 写进仓库。
   - 执行后核对查询与期望结果：目标 `tr`/`best` 为 0 行，两条目标 rev 为 0 行，其他行与 rev 未被改动，`tr`/`best`/`line`/`model` 中不存在非空 rev 指向不存在 rev 的悬空引用；如任一结果不符合，保留预检/后检输出，按备份恢复或另行排查，不继续手工删行。
3. 更新 `videosub-cf/README.md`：在数据/部署相关位置加一条指向 `docs/maintenance.md` 的简短入口，说明调试遗留数据的清理步骤见该文档；不把大段 SQL 塞进 README。

不改文件：`videosub-cf/src/**`、路由、schema、`migrations/**`、客户端 `videosub/**`、测试框架代码；不新增依赖，不改接口和协议。若本单落地时被排入某版本里程碑，按规则同步该版本里程碑内的 `CHANGELOG.md` 条目；不写入根目录 `CHANGELOG.md`。

### SQL 语义与一致性说明

- `best` 是 `tr` 的派生行：预检保证目标行只对应探针这一条 `tr` 和这一条 `best`，同时删掉两者后没有剩余 `tr` 需要重算 best，也不会留下指向已删 `tr` 的孤立 `best`。
- `rev` 账本：先删派生/数据行，再删 rev；rev 删除带 `NOT EXISTS` 守卫，只有确实没有任何 `tr`/`best`/`line`/`model` 引用时才删除，所以不会产生悬空引用。目标 rev 不被其他数据处理路径依赖，没有真实客户端持有这些 rev 的 `localRev`，删除后其他客户端拉取其他行不受影响；若存在已同步过该 rev 的客户端，本路径不适用，需保留 rev 行。
- 重复执行：目标行和 rev 已不存在时三条 DELETE 均为 no-op；守卫保证不会误删在窗口内但被其他行引用的 rev。
- 不删除 `line` 表中可能存在的 `__probe__` 行：工单记录的探针写入是 `tr` 及其同批 `best`、两条 `rev`，清理 SQL 不扩大到未确认归属的 `line` 行；预检会打印该行是否存在，若存在但引用目标 rev 则停止执行。

## 实施步骤

1. 先写 `cleanup-probe.sql`、`maintenance.md` 和 README 入口；人工核对 SQL 条件、窗口常量、目标 ID 与工单评论一致。
2. 在临时本地 D1 做演练（不碰远端数据、不污染仓库持久化目录）：
   - 以临时 `--persist-to` 目录应用本地迁移，建立与生产一致的表结构。
   - 种入夹具：探针 `tr` 与对应 `best`、两条目标 rev、一个正常对照行（含它自己的 `tr`/`best`/`rev`），以及一条同批但被其他行共享 rev 的场景用于守卫验证。
   - 先跑文档中的预检查询，核对返回行数与期望一致；再以 `npx wrangler d1 execute videosub --local --persist-to {临时目录} -c ... --file videosub-cf/docs/cleanup-probe.sql` 执行清理脚本（实际从 `videosub-cf/` 运行，路径按当次命令调整）。
   - 正常场景核对：目标 `tr`/`best`/两条 `rev` 消失，对照行及其 rev 保持原样，所有表没有悬空 rev 引用；再执行一次脚本，确认无额外变化。
   - 共享 rev 场景核对：目标数据行被删除后，只要还有别行引用该 rev，守卫会保留 rev 行，且没有悬空引用；再手工清理别行或重新种夹具验证不会误删对照数据。
   - 记录两条场景的预检/后检输出作为验证结果，不新增自动化测试代码；这是针对一次性调试数据的手工运维脚本，回归价值在文档与演练记录。
3. 运行文档/脚本静态检查：确认 SQL 文件不在 `migrations/`、没有提交备份或真实配置、README 链接和相对路径正确；按仓库规则跑 `compileall` 不涉及（未改 Python）、若测试套件不需重跑则说明仅文档变更，提交前按范围检查 `git diff`，并用 `ticket.py check`、`milestone.py check` 确认仓库文档一致。
4. 实际远端清理不在本计划的本地演练范围内自动执行：本地验证完成后汇报；需要我连远端 D1 执行时，另行确认（会修改远端数据且需要 Cloudflare 登录与 `wrangler.deploy.toml`）。执行后按文档跑后检查询并记录输出；若失败由 D1 事务回滚，保留备份和日志，不重复盲目执行。

## 详细验收标准

1. `videosub-cf/docs/maintenance.md` 提供可直接照做的预检 SQL、备份命令、原子执行命令、后检 SQL、风险/适用条件；`videosub-cf/docs/cleanup-probe.sql` 是文档所引用的实际清理脚本；README 有入口。
2. 临时本地 D1 演练通过：正常与共享 rev 两种场景均满足上面的期望结果，目标探针数据被清除、对照数据不变、无悬空 rev 引用、重复执行安全。
3. 没有新增或修改 Worker 接口、业务代码、schema、迁移、客户端代码或依赖；工单/里程碑检查通过，工作区只包含本单文档/SQL 改动（及必要的 CHANGELOG）。
4. 远端清理（需要另行确认）执行后，后检查询确认目标数据消失、对照数据不变、无悬空 rev 引用。

## 风险与恢复方式

- 最大风险是误删非探针数据或让客户端持有的 `localRev` 失效。防护是三层：人工确认调试归属与未被客户端消费；预检查询必须全部符合期望才执行；SQL 的 `NOT EXISTS` 守卫和时间/ID 精确条件限制删除范围。
- 远端执行中断或失败：`--file` 走 D1 import 事务，失败回到执行前状态；仍应先导出备份，以便异常时用导出文件恢复。硬删除不写入撤销记录。
- 配置/凭据风险：`wrangler.deploy.toml` 与 token 只在本地使用，不进入仓库、文档或评论；备份文件、演练目录同样不提交。
- 若验证中发现 D1 对这批执行的实际行为与 wrangler 文档不符（如未按事务回滚），停止远端执行并在评论记录证据，再调整执行方式；不在未验证情况下改用多条 `--command`。

## 待确认事项

1. 确认清理范围就是上述 `__probe__` 探针 `tr`、对应 `best` 与两条 `rev`，不删除可能存在的 `line` 行；并确认这批调试 rev 未被真实客户端同步消费。若有任何一条不成立，请指出要调整的清理范围。
2. 实现并完成本地演练后，远端 D1 的实际清理是另等我说可以再执行，还是届时只交付文档/脚本即可？
